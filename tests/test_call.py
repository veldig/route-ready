import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from xml.etree import ElementTree

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from twilio.request_validator import RequestValidator

from app import create_app
from dispatch import DispatchStore, Roster


def setup(socket, sid="CA_demo", caller="+12025550109", **fields):
    socket.send_json({"type": "setup", "callSid": sid, "from": caller, **fields})


def say(socket, text):
    socket.send_json({"type": "prompt", "voicePrompt": text, "last": True})
    reply = socket.receive_json()
    assert reply["type"] == "text" and reply["last"] is True
    return reply["token"]


def rows(db):
    with closing(sqlite3.connect(db)) as connection:
        return connection.execute(
            "SELECT route_id, driver_id, start_minute FROM assignments ORDER BY route_id"
        ).fetchall()


@pytest.fixture
def demo(tmp_path):
    db = tmp_path / "dispatch.sqlite3"
    with TestClient(create_app(db_path=db)) as client:
        yield client, db


def test_voice_twiml(demo):
    client, _ = demo
    twiml = ElementTree.fromstring(client.post("/voice").text)
    relay = twiml.find("./Connect/ConversationRelay")
    assert relay.get("url") == "wss://example.invalid/relay"
    assert relay.get("interruptible") == relay.get("reportInputDuringAgentSpeech") == "speech"
    assert relay.get("welcomeGreeting").startswith("Route Ready")
    assert twiml.find("Hangup") is not None


def test_confirm_once_and_persist(demo):
    client, db = demo
    with client.websocket_connect("/relay") as call:
        setup(call)
        assert "no open offer" in say(call, "confirm assignment")
        call.send_json({"type": "prompt", "voicePrompt": "confirm assignment", "last": False})
        proposal = say(call, "Who can cover North Loop?")
        assert "Maya Ortiz for North Loop, tomorrow at 9 A.M. Eastern" in proposal
        assert rows(db) == []
        assert say(call, "yes") == proposal
        assert say(call, "Confirm assignment?") == proposal
        assert rows(db) == []
        assert say(call, "Confirm assignment.").startswith("Assigned:")
        assert say(call, "Confirm assignment.").startswith("Already assigned:")
        assert rows(db) == [("north-loop", "maya", 540)]
    with client.websocket_connect("/relay") as call:
        setup(call, sid="CA_replay")
        assert say(call, "North Loop").startswith("Already assigned:")
        assert "No driver" in say(call, "North Express")
    with client.websocket_connect("/relay") as call:
        setup(call, sid="CA_judge", caller="+12025550108")
        assert say(call, "North Loop").startswith("I can offer")


def test_clarify_cancel_and_no_driver(demo):
    client, db = demo
    with client.websocket_connect("/relay") as call:
        setup(call)
        assert "North Loop or North Express" in say(call, "Can someone cover North?")
        assert "Maya Ortiz for North Express" in say(call, "The express one")
        assert "No assignment recorded" in say(call, "No, don't confirm assignment")
        assert "no open offer" in say(call, "Confirm assignment")
        assert "No driver can cover River Run" in say(call, "Who can cover River Run?")
        assert "Which route" in say(call, "Blue Ridge")
        assert "scheduled departures" in say(call, "North Loop at noon")
        assert "scheduled departures" in say(call, "Airport Loop next Monday")
        assert rows(db) == []


def test_interruption_and_route_switch(demo):
    client, db = demo
    with client.websocket_connect("/relay") as call:
        setup(call)
        proposal = say(call, "North Loop")
        call.send_json({"type": "interrupt", "utteranceUntilInterrupt": "I can offer Maya"})
        assert say(call, "confirm assignment") == proposal
        assert rows(db) == []
        assert "Devon Park for Airport Loop" in say(call, "Actually, Airport Loop")
        assert say(call, "confirm assignment").startswith("Assigned:")
        assert rows(db) == [("airport-loop", "devon", 660)]


def test_hangup_discards_offer(demo):
    client, db = demo
    with client.websocket_connect("/relay") as call:
        setup(call)
        assert say(call, "North Loop").startswith("I can offer")
    with client.websocket_connect("/relay") as call:
        setup(call, sid="CA_second")
        assert "no open offer" in say(call, "confirm assignment")
    assert rows(db) == []


@pytest.mark.parametrize("rival", ["north-loop", "north-express"])
def test_concurrent_confirmations_recheck_route_and_driver(tmp_path, rival):
    path = tmp_path / "dispatch.sqlite3"
    store = DispatchStore(path, Roster())
    scope, date = "caller", "2027-01-25"
    _, one = store.lookup_roster(scope, date, "north-loop")
    _, two = store.lookup_roster(scope, date, rival)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda p: store.confirm(scope, date, p), [one, two]))
    assert sorted(results) == ["assigned", "changed"]
    winner = one if results[0] == "assigned" else two
    assert store.confirm(scope, date, winner) == "duplicate"
    assert len(rows(path)) == 1


@pytest.mark.parametrize("tool_result", ["north-loop", "river-run", "other_schedule", None])
def test_signed_live_protocol_and_model_allowlist(tmp_path, tool_result):
    root = "https://dispatch.example"
    auth = "unit-test-auth"
    sid = "AC_unit_test"
    signer = RequestValidator(auth)
    requests = []

    def openai(request):
        body = json.loads(request.content)
        requests.append(body)
        assert request.url.path == "/v1/chat/completions"
        if tool_result is None:
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [{
            "function": {"name": "lookup_roster", "arguments": json.dumps({"route": tool_result})}
        }]}}]})

    db = tmp_path / "live.sqlite3"
    app = create_app(
        db_path=db, public_base=root, auth_token=auth, account_sid=sid,
        openai_key="unit-test-key", model_transport=httpx.MockTransport(openai),
    )
    with TestClient(app) as client:
        form = {"AccountSid": sid, "CallSid": "CA_demo"}
        assert client.post("/voice", data=form).status_code == 403
        voice_sig = signer.compute_signature(f"{root}/voice", form)
        twiml = client.post("/voice", data=form, headers={"X-Twilio-Signature": voice_sig})
        assert 'url="wss://dispatch.example/relay"' in twiml.text
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/relay"):
                pass
        signature = signer.compute_signature("wss://dispatch.example/relay/", {})
        with client.websocket_connect("/relay", headers={"X-Twilio-Signature": signature}) as call:
            setup(call, accountSid=sid)
            answer = say(call, "Who can cover North Loop?")
            assert len(requests) == 1
            enum = requests[0]["tools"][0]["function"]["parameters"]["properties"]["route"]["enum"]
            assert enum == ["north-loop", "clarify", "other_schedule"]
            assert rows(db) == []
            if tool_result == "north-loop":
                assert "Maya Ortiz" in answer
                assert say(call, "confirm assignment").startswith("Assigned:")
                assert rows(db) == [("north-loop", "maya", 540)]
            else:
                assert "Which route" in answer
                assert "no open offer" in say(call, "confirm assignment")
                assert rows(db) == []
            assert len(requests) == 1
