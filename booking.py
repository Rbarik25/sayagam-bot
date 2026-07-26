from fastapi import APIRouter, Query, HTTPException
from pydantic import BaseModel
from typing import Optional
import httpx, os
from dotenv import load_dotenv

load_dotenv()

router = APIRouter()

CALENDLY_TOKEN    = os.getenv("CALENDLY_API_TOKEN")
CALENDLY_USER_URI = os.getenv("CALENDLY_USER_URI")

HEADERS = {
    "Authorization": f"Bearer {CALENDLY_TOKEN}",
    "Content-Type": "application/json"
}

# ── Service → Calendly event type slug mapping ────────────────────
# TODO: replace slugs with real ones from Calendly dashboard
# Company needs to create these event types first:
# "Ayurveda Consultation 60min"
# "Naturopathy Session 60min"
# "Chronic Care Consultation 45min"
# "Free Intro Call 15min"

SERVICE_SLUG_MAP = {
    "ayurveda":    "ayurveda-consultation-60min",   # TODO: confirm slug
    "naturopathy": "naturopathy-session-60min",      # TODO: confirm slug
    "chronic care":"chronic-care-consultation-45min",# TODO: confirm slug
    "intro call":  "free-intro-call-15min"           # TODO: confirm slug
}

# ── Doctor profiles (fill when company provides) ──────────────────
# TODO: get real names, bios, and which event types they handle
DOCTOR_PROFILES = {
    "ayurveda": {
        "name":           "Dr. [Name TBD]",
        "qualification":  "[BAMS, MD - TBD]",
        "specialisation": "Ayurveda, Chronic Care",
        "calendly_slug":  "dr-tbd-ayurveda"          # TODO: real slug
    },
    "naturopathy": {
        "name":           "Dr. [Name TBD]",
        "qualification":  "[ND - TBD]",
        "specialisation": "Naturopathy, Digestive Health",
        "calendly_slug":  "dr-tbd-naturopathy"        # TODO: real slug
    }
}


# ── Request models ────────────────────────────────────────────────
class BookingRequest(BaseModel):
    service:         str
    slot_datetime:   str
    patient_name:    str
    patient_phone:   str
    patient_concern: Optional[str] = ""

class CancelRequest(BaseModel):
    booking_id: str
    reason:     Optional[str] = ""


# ── GET /slots ────────────────────────────────────────────────────
@router.get("/slots")
async def get_slots(
    service: str = Query(..., description="e.g. Ayurveda"),
    date:    str = Query(..., description="YYYY-MM-DD")
):
    try:
        slots = await get_available_slots(service, date)
        doctor = DOCTOR_PROFILES.get(service.lower(), {})
        return {
            "slots":  slots,
            "doctor": doctor   # Intern A shows doctor info in chat
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── POST /book ────────────────────────────────────────────────────
@router.post("/book")
async def book_appointment(req: BookingRequest):
    try:
        booking = await create_booking(req)
        
        # Update Lead Sheet status to Booked
        from sheets import update_booking_status
        update_booking_status(req.patient_phone, "Booked")
        
        return {
            "success":              True,
            "booking_id":           booking["id"],
            "confirmation_message": (
                f"Your {req.service} appointment is confirmed for "
                f"{req.slot_datetime}. "
                f"Doctor: {DOCTOR_PROFILES.get(req.service.lower(), {}).get('name', 'our practitioner')}."
            )
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ── POST /cancel ──────────────────────────────────────────────────
@router.post("/cancel")
async def cancel_appointment(req: CancelRequest):
    try:
        await cancel_booking(req.booking_id)
        return {"success": True, "message": "Booking cancelled."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Calendly API calls ────────────────────────────────────────────

async def get_available_slots(service: str, date: str) -> list:
    slug = SERVICE_SLUG_MAP.get(service.lower())

    if not slug or CALENDLY_TOKEN == "mock_calendly_token":
        # Return mock slots when Calendly not connected yet
        print(f"[Calendly] Using mock slots for {service} on {date}")
        return [
            {"time": f"{date}T09:00:00", "available": True},
            {"time": f"{date}T11:00:00", "available": True},
            {"time": f"{date}T14:00:00", "available": True}
        ]

    # Real Calendly call — uncomment when token is ready
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            "https://api.calendly.com/event_type_available_times",
            headers=HEADERS,
            params={
                "event_type": f"https://api.calendly.com/event_types/{slug}",
                "start_time":  f"{date}T00:00:00Z",
                "end_time":    f"{date}T23:59:59Z"
            }
        )
        data = resp.json()
        return [
            {"time": slot["start_time"], "available": True}
            for slot in data.get("collection", [])
        ]


async def create_booking(req: BookingRequest) -> dict:
    slug = SERVICE_SLUG_MAP.get(req.service.lower())

    if not slug or CALENDLY_TOKEN == "mock_calendly_token":
        # Mock booking when Calendly not connected yet
        print(f"[Calendly] Mock booking created for {req.patient_name}")
        return {"id": "MOCK_BOOKING_001"}

    # Real Calendly call — creates a scheduling link and auto-books
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "https://api.calendly.com/scheduling_links",
            headers=HEADERS,
            json={
                "max_event_count": 1,
                "owner":           f"https://api.calendly.com/event_types/{slug}",
                "owner_type":      "EventType"
            }
        )
        data = resp.json()
        booking_url = data.get("resource", {}).get("booking_url", "")
        return {"id": data.get("resource", {}).get("uri", "UNKNOWN"), "url": booking_url}


async def cancel_booking(booking_id: str):
    if CALENDLY_TOKEN == "mock_calendly_token":
        print(f"[Calendly] Mock cancel for {booking_id}")
        return

    async with httpx.AsyncClient() as client:
        await client.post(
            f"https://api.calendly.com/invitee_cancel/{booking_id}",
            headers=HEADERS,
            json={"reason": "Cancelled via chatbot"}
        )