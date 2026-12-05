"""Place one scripted Twilio call and check the local assignment ledger."""

import argparse
import hmac
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from twilio.base.exceptions import TwilioRestException
from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse

EASTERN = ZoneInfo("America/Indiana/Indianapolis")
PHONE = re.compile(r"\+1[2-9]\d{9}")
FINISHED = {"completed", "busy", "failed", "no-answer", "canceled"}


def script():
    response = VoiceResponse()
    response.pause(length=5)
    for text, wait in (
        ("Who can cover North?", 6),
        ("North Loop", 10),
        ("Confirm assignment", 8),
        ("Confirm assignment", 8),
    ):
        response.say(text, voice="Polly.Joanna")
        response.pause(length=wait)
    response.hangup()
    return str(response)


def assignments(db_path, scope, date):
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return db.execute(
            """SELECT route_id, driver_id, start_minute FROM assignments
               WHERE scope = ? AND service_date = ? ORDER BY route_id""",
            (scope, date),
        ).fetchall()


def require(name):
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"Missing {name}. Load your local .env first.")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--place-call", action="store_true", help="Place one billable call.")
    args = parser.parse_args()
    if not args.place_call:
        print(script())
        return

    caller = require("TWILIO_TEST_FROM")
    destination = require("TWILIO_TEST_TO")
    if not PHONE.fullmatch(caller) or not PHONE.fullmatch(destination) or caller == destination:
        raise SystemExit("Set two distinct +1 test numbers in E.164 format.")
    account_sid, token = require("TWILIO_ACCOUNT_SID"), require("TWILIO_AUTH_TOKEN")
    origin = require("PUBLIC_BASE_URL")
    db_path = os.getenv("DISPATCH_DB", "instance/dispatch.sqlite3")
    scope = hmac.digest(token.encode(), caller.encode(), "sha256").hex()
    date = (datetime.now(EASTERN).date() + timedelta(days=1)).isoformat()

    try:
        response = httpx.get(f"{origin}/health", timeout=5)
        response.raise_for_status()
        if response.json().get("mode") != "live":
            raise SystemExit("Public endpoint is not in live mode. No call placed.")
        if assignments(db_path, scope, date):
            raise SystemExit("The test caller already has a booking for tomorrow. Use a fresh rehearsal database.")
        client = Client(account_sid, token, http_client=TwilioHttpClient(timeout=8))
        numbers = client.incoming_phone_numbers.list(phone_number=destination, limit=1)
        if not numbers or numbers[0].voice_url != f"{origin}/voice":
            raise SystemExit("Configure the owned destination number with the direct /voice webhook first.")
        if (numbers[0].voice_method or "").upper() != "POST":
            raise SystemExit("Set the destination number's voice webhook method to POST.")
        call = client.calls.create(from_=caller, to=destination, twiml=script(), time_limit=70)
        print(f"Outbound call {call.sid}", flush=True)
        deadline = time.monotonic() + 100
        while call.status not in FINISHED and time.monotonic() < deadline:
            time.sleep(2)
            call = client.calls(call.sid).fetch()
        if call.status != "completed":
            raise SystemExit(f"Call status: {call.status}. Check the Twilio call log before retrying.")
        if assignments(db_path, scope, date) != [("north-loop", "maya", 540)]:
            raise SystemExit("Call completed, but the expected single North Loop assignment was not found.")
        print("Verified one North Loop assignment for Maya Ortiz at 9:00 a.m. Eastern.")
    except TwilioRestException as error:
        raise SystemExit(f"Twilio request failed (HTTP {error.status}, code {error.code}). Check the Console.") from None
    except (httpx.HTTPError, sqlite3.Error, ValueError) as error:
        raise SystemExit(f"Smoke test stopped ({type(error).__name__}). Check the public endpoint and database path.") from None


if __name__ == "__main__":
    main()
