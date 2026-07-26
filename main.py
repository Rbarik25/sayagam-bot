from fastapi import FastAPI, Request, BackgroundTasks
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import httpx, os
from dotenv import load_dotenv
from booking import router as booking_router
from sheets import write_lead, update_booking_status

load_dotenv()

app=FastAPI()
app.include_router(booking_router)

WATI_API_URL=os.getenv("WATI_API_URL")
WATI_API_TOKEN=os.getenv("WATI_API_TOKEN")
INTERN_A_URL=os.getenv("INTERN_A_CHAT_URL")
#--Wati sends incoming Whatsapp messages here--------#
@app.post("/webhook/wati")
async def wati_webhook(request:Request, background_tasks: BackgroundTasks):
    body=await request.json()
    background_tasks.add_task(process_message, body)
    return JSONResponse(content={"status":"ok"},status_code=200)
async def process_message(body:dict):
    wa_id=body.get("waId")
    text=body.get("text", {}).get("body","")
    
    if not text or not wa_id:
        return #ignore non-text evenvts
    print(f"[Wati] message from {wa_id}:{text}")

    async with httpx.AsyncClient() as client:

        #1.Call Intern A's /chat
        try:
            bot_resp=await client.post(INTERN_A_URL,json={
                "session_id":wa_id,
                "message": text,
                "language": wa_id
            }, timeout=30)
            data=bot_resp.json()
        except Exception as e:
            print(f"[Error] Intern A unreachable: {e}")
            print(f"[Debug] URL being called: {INTERN_A_URL}")
            return
        
        reply=data.get("reply","")
        events=data.get("events",[])

        #2.Handle events from Intern A
        await handle_bot_events(events, wa_id, client)

        #3. Send reply back to user
        await send_whatsapp_message(wa_id, reply, client)
async def handle_bot_events(events: list, wa_id:str, client:httpx.AsyncClient):
    for event in events:
        etype=event.get("type")

        if etype=="lead_captured":
            write_lead(wa_id,event.get("data",{}))

        elif etype=="booking_confirmed":
            update_booking_status(wa_id,"Booked")
            await send_template(wa_id,"booking_confirmation",[
                event["data"]["service"],
                event["data"]["datetime"]
            ],client)
        
        elif etype=="booking_started":
            print(f"[CRM] Booking flow started for {wa_id}")

async def send_whatsapp_message(phone:str, message:str, client:httpx.AsyncClient):
    await client.post(
        f"{WATI_API_URL}/api/v1/sendSessionMessage/{phone}",
        json={"messageText":message},
        headers={"Authorization": f"Bearer {WATI_API_TOKEN}"}
    )

async def send_template(phone:str, template_name:str, params:list, client:httpx.AsyncClient):
    await client.post(
        f"{WATI_API_URL}/api/v1/sendTemplateMessage",
        json={
            "whatsappNumber":phone,
            "template_name":template_name,
            "broadcast_name":template_name,
            "parameters":[
                {"name":f"{{{{{i+1}}}}}","value":v}
                for i, v in enumerate(params)
            ]
        },
        headers={"Authorization":f"Bearer {WATI_API_TOKEN}"}
    )

def write_to_lead_sheet(data:dict,phone:str):
    write_lead(phone,data)

# ── n8n calls these ───────────────────────────────────────────────

@app.post("/send-reminder")
async def send_reminder(request: Request):
    body = await request.json()
    phone    = body.get("phone")
    service  = body.get("service")
    datetime = body.get("datetime")

    async with httpx.AsyncClient() as client:
        await send_template(phone, "appointment_reminder", [datetime], client)

    print(f"[n8n] Reminder sent to {phone} for {service} at {datetime}")
    return {"status": "reminder sent"}


@app.post("/send-nudge")
async def send_nudge(request: Request):
    body = await request.json()
    phone   = body.get("phone")
    name    = body.get("name")
    service = body.get("service")

    async with httpx.AsyncClient() as client:
        await send_template(phone, "re_engagement_nudge", [name, service], client)

    print(f"[n8n] Nudge sent to {name} ({phone}) for {service}")
    return {"status": "nudge sent"}


@app.get("/leads/unbooked")
async def get_unbooked_leads():
    from sheets import get_sheet
    sheet   = get_sheet()
    records = sheet.get_all_records()
    return [r for r in records if r.get("Booking Status") == "Enquired"]


@app.get("/leads/queued")
async def get_queued_leads():
    from sheets import get_sheet
    sheet   = get_sheet()
    records = sheet.get_all_records()
    return [r for r in records if r.get("Drip Sent") == "None" and r.get("Email")]

@app.post("/mock-mailchimp")
async def mock_mailchimp(request: Request):
    body = await request.json()
    print(f"[Mailchimp] Would add: {body}")
    return {"status": "queued"}

# ── MOCK ENDPOINTS — remove these when real APIs are ready ────────

@app.post("/mock-intern-a")
async def mock_intern_a(request: Request):
    body = await request.json()
    print(f"[Mock Intern A] Received: {body}")
    return {
        "reply": "Based on what you shared, our Ayurveda chronic care programme may help. Would you like to book?",
        "intent": "intent_symptom_triage",
        "language": "en",
        "events": [
            {
                "type": "lead_captured",
                "data": {
                    "name": "Test Patient",
                    "phone": body.get("session_id"),
                    "condition": "joint pain",
                    "language": "en"
                }
            }
        ]
    }

@app.post("/mock-wati/api/v1/sendSessionMessage/{phone}")
async def mock_wati_send(phone: str, request: Request):
    body = await request.json()
    print(f"[Mock Wati] Sending to {phone}: {body['messageText']}")
    return {"result": True}

@app.post("/mock-wati/api/v1/sendTemplateMessage")
async def mock_wati_template(request: Request):
    body = await request.json()
    print(f"[Mock Wati] Template '{body['template_name']}' → {body['whatsappNumber']}")
    print(f"[Mock Wati] Params: {body['parameters']}")
    return {"result": True}