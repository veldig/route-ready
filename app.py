"""FastAPI transport for Twilio Conversation Relay and local call fixtures."""

import asyncio
import hmac
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element, SubElement, tostring
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from twilio.request_validator import RequestValidator

from agent import Call, Interpreter
from dispatch import DispatchStore, Roster

LOG = logging.getLogger(__name__)
EASTERN = ZoneInfo("America/Indiana/Indianapolis")
GREETING = "Route Ready dispatch demo. Which route needs coverage tomorrow?"


def create_app(
    *, db_path="instance/dispatch.sqlite3", public_base=None, auth_token=None,
    account_sid=None, openai_key=None, model="gpt-5.4-mini", model_transport=None,
):
    live = any((public_base, auth_token, account_sid, openai_key))
    validator = None
    if live:
        url = urlsplit(public_base or "")
        if (
            url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path or url.query or url.fragment
            or not auth_token or not account_sid or not openai_key
        ):
            raise ValueError("Set PUBLIC_BASE_URL to a bare HTTPS origin and set both Twilio secrets/IDs and OPENAI_API_KEY.")
        validator = RequestValidator(auth_token)

    https_origin = public_base or "https://example.invalid"
    wss_origin = https_origin.replace("https://", "wss://", 1)
    roster = Roster()

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = DispatchStore(db_path, roster)
        if not live:
            app.state.interpreter = Interpreter()
            yield
            return
        async with httpx.AsyncClient(
            base_url="https://api.openai.com/v1/",
            headers={"Authorization": f"Bearer {openai_key}"},
            transport=model_transport,
        ) as http:
            app.state.interpreter = Interpreter(http, model)
            yield

    app = FastAPI(lifespan=lifespan)

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": "live" if live else "local"}

    @app.post("/voice")
    async def voice(request: Request):
        if validator:
            if request.url.query:
                raise HTTPException(403)
            form = await request.form()
            signature = request.headers.get("x-twilio-signature", "")
            if not validator.validate(f"{https_origin}/voice", form, signature):
                raise HTTPException(403)
            if form.get("AccountSid") != account_sid:
                raise HTTPException(403)
        twiml = Element("Response")
        SubElement(SubElement(twiml, "Connect"), "ConversationRelay", {
            "url": f"{wss_origin}/relay",
            "welcomeGreeting": GREETING,
            "language": "en-US",
            "ttsProvider": "Amazon",
            "interruptible": "speech",
            "reportInputDuringAgentSpeech": "speech",
            "ignoreBackchannel": "true",
            "echoPromptFiltering": "true",
            "hints": ",".join([route["name"] for route in roster.routes.values()]),
        })
        SubElement(twiml, "Hangup")
        return Response(tostring(twiml, encoding="utf-8"), media_type="application/xml")

    @app.websocket("/relay")
    async def relay(socket: WebSocket):
        if validator:
            signature = socket.headers.get("x-twilio-signature", "")
            # Twilio's voice WSS signing can include a trailing slash.
            if socket.url.query or not any(
                validator.validate(f"{wss_origin}/relay{suffix}", {}, signature)
                for suffix in ("", "/")
            ):
                await socket.close(code=1008)
                return
        await socket.accept()
        try:
            async with asyncio.timeout(180):
                setup = await asyncio.wait_for(socket.receive_json(), timeout=10)
                if not isinstance(setup, dict) or setup.get("type") != "setup":
                    await socket.close(code=1008)
                    return
                call_sid = setup.get("callSid")
                if not isinstance(call_sid, str) or not call_sid or (
                    live and setup.get("accountSid") != account_sid
                ):
                    await socket.close(code=1008)
                    return
                caller = str(setup.get("from", ""))
                identity = caller if re.fullmatch(r"\+[1-9]\d{6,14}", caller) else call_sid
                scope = hmac.digest(
                    (auth_token or "local-demo").encode(), identity.encode(), "sha256"
                ).hex()
                day = (datetime.now(EASTERN).date() + timedelta(days=1)).isoformat()
                call = Call(app.state.store, app.state.interpreter, scope, day)
                while True:
                    event = await asyncio.wait_for(socket.receive_json(), timeout=50)
                    if not isinstance(event, dict):
                        continue
                    kind = event.get("type")
                    if kind == "interrupt":
                        call.interrupt()
                    if kind == "error":
                        LOG.warning("Conversation Relay error event")
                    if kind != "prompt" or event.get("last") is not True:
                        continue
                    transcript = event.get("voicePrompt")
                    if not isinstance(transcript, str) or not transcript.strip():
                        continue
                    reply = await call.respond(transcript if len(transcript) <= 500 else "")
                    await socket.send_json({"type": "text", "token": reply, "last": True})
        except TimeoutError:
            await socket.send_json({"type": "end"})
            await socket.close()
        except WebSocketDisconnect:
            pass
        except ValueError:
            await socket.close(code=1003)

    return app


app = create_app(
    db_path=os.getenv("DISPATCH_DB", "instance/dispatch.sqlite3"),
    public_base=os.getenv("PUBLIC_BASE_URL"),
    auth_token=os.getenv("TWILIO_AUTH_TOKEN"),
    account_sid=os.getenv("TWILIO_ACCOUNT_SID"),
    openai_key=os.getenv("OPENAI_API_KEY"),
    model=os.getenv("DISPATCH_MODEL", "gpt-5.4-mini"),
)
