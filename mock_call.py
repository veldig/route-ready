"""Rehearse the demo over a real local HTTP and WebSocket connection."""

import argparse
import asyncio
import json
from uuid import uuid4
from xml.etree import ElementTree

import httpx
from websockets.asyncio.client import connect


async def main(port):
    origin = f"127.0.0.1:{port}"
    async with httpx.AsyncClient(base_url=f"http://{origin}", timeout=5) as client:
        response = await client.post("/voice")
        response.raise_for_status()
        greeting = ElementTree.fromstring(response.text).find("./Connect/ConversationRelay")
        print("Dispatch >", greeting.get("welcomeGreeting"))
    async with connect(f"ws://{origin}/relay") as socket:
        await socket.send(json.dumps({"type": "setup", "callSid": f"CA{uuid4().hex}"}))
        for line in (
            "Who can cover North?", "North Loop", "Confirm assignment",
            "Confirm assignment", "Can anyone cover River Run?",
        ):
            print("Caller   >", line)
            await socket.send(json.dumps({"type": "prompt", "voicePrompt": line, "last": True}))
            reply = json.loads(await asyncio.wait_for(socket.recv(), 5))
            print("Dispatch >", reply["token"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    asyncio.run(main(parser.parse_args().port))
