"""Manual end-to-end WebSocket check.

The test suite covers the hub and channel authorisation as units; this drives
two real sockets against a running server, which is the part unit tests cannot
speak to.

    WS_ENABLED=true docker compose up -d --force-recreate api
    docker compose run --rm api python scripts/ws_check.py
"""

import asyncio
import json
import os
import urllib.request

import websockets

BASE = os.environ.get("ACHIVY_BASE", "http://api:8080/v1")
WS = os.environ.get("ACHIVY_WS", "ws://api:8080/v1/ws")


def post(path: str, body: dict, token: str | None = None) -> dict:
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode(),
        headers={
            "content-type": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    return json.loads(urllib.request.urlopen(request).read())


async def main() -> None:
    suffix = os.urandom(3).hex()
    sender = post(
        "/auth/signup",
        {
            "email": f"ws-a-{suffix}@hey.com",
            "name": "WS One",
            "handle": f"wsa{suffix}",
            "password": "socket-test",
            "agreedToTerms": True,
        },
    )
    listener = post(
        "/auth/signup",
        {
            "email": f"ws-b-{suffix}@hey.com",
            "name": "WS Two",
            "handle": f"wsb{suffix}",
            "password": "socket-test",
            "agreedToTerms": True,
        },
    )

    thread = post("/conversations", {"userId": listener["user"]["id"]}, sender["accessToken"])
    channel = f"conversation:{thread['id']}"

    async with websockets.connect(f"{WS}?token={listener['accessToken']}") as socket:
        print("ready      :", json.loads(await socket.recv()))

        await socket.send(json.dumps({"action": "subscribe", "channel": channel}))
        print("subscribed :", json.loads(await socket.recv()))

        await socket.send(json.dumps({"action": "subscribe", "channel": "conversation:not-mine"}))
        print("refused    :", json.loads(await socket.recv()))

        post(
            f"/conversations/{thread['id']}/messages",
            {"type": "text", "text": "6am tomorrow? no excuses"},
            sender["accessToken"],
        )
        pushed = json.loads(await asyncio.wait_for(socket.recv(), timeout=5))
        print("pushed     :", pushed)
        assert pushed["channel"] == channel and pushed["type"] == "message"

    print("\nPASS: an HTTP write reached a live socket in real time")


if __name__ == "__main__":
    asyncio.run(main())
