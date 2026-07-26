import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime, timezone
import os
from dotenv import load_dotenv

load_dotenv()

SCOPES=[
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

def get_sheet():
    cred=Credentials.from_service_account_file(
        "service_account.json",
        scopes=SCOPES
    )
    client=gspread.authorize(cred)
    sheet=client.open_by_key(os.getenv("GOOGLE_SHEET_ID"))
    return sheet.sheet1
def write_lead(phone:str,data:dict):
    """
    Called every time lead_captured fires,
    Checks for duplicates first: same phone=update, not new row.
    """
    print(f"[Sheet] write_lead called for {phone} with data: {data}")
    sheet=get_sheet()
    existing=sheet.get_all_records()

    timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    #Check for duplicate phone
    for i, row in enumerate(existing):
        if str(row.get("Phone"))==str(phone):
            #Update existing row instead of adding duplicate
            row_number=i+2 # +2 because sheet is 1-indexed and row 1 is headers
            sheet.update(f"A{row_number}:I{row_number}",[[
                timestamp,
                data.get("name",row.get("Name","")),
                phone,
                data.get("email",row.get("Email","")),
                data.get("condition",row.get("Condition","")),
                data.get("service",row.get("Service","")),
                data.get("language",row.get("Language","")),
                row.get("Booking Status","Enquired"),
                row.get("Drip Sent","None")
            ]])
            print(f"[Lead Sheet] Updated existing lead for {phone}")
            return
        #New lead:append row
    sheet.append_row([
        timestamp,
        data.get("name",""),
        phone,
        data.get("email",""),
        data.get("condition",""),
        data.get("service",""),
        data.get("language",""),
        "Enquired", #default Booking Status
        "None"      #default Drip Sent
        ])
    print(f"[Lead Sheet] New lead written for {phone}")

def update_booking_status(phone:str, status:str):
    """
    Called by Intern B when booking is confired/cancelled.
    status='Booked' | 'No-show' | 'Cancelled'
    """
    sheet=get_sheet()
    existing=sheet.get_all_records()

    for i,row in enumerate(existing):
        if str(row.get("Phone"))==str(phone):
            row_number=i+2
            sheet.update(f"H{row_number}",[[status]])
            print(f"[Lead Sheet] Booking status updated to'{status}' for {phone}")
            return
        print(f"[Lead Sheet] Phone {phone} not found for status update")