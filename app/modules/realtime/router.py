"""The WebSocket endpoint.

Off by default, and that is a cost decision rather than an oversight. Cloud Run
bills CPU for a request's entire duration and a WebSocket is one long request:
the free tier's 180k vCPU-seconds is about 50 instance-hours a month, so a
single socket held open all day for a month is a 14x overrun from one user.
Polling covers the same two surfaces at a few thousand cheap requests a day.

Turn it on with WS_ENABLED=true when the numbers justify it.
"""

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import SessionFactory
from app.core.errors import TokenExpired, TokenInvalid
from app.core.security import decode_access_token
from app.modules.realtime.hub import hub
from app.modules.users.models import User

log = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])

CLOSE_POLICY_VIOLATION = 1008
CLOSE_GOING_AWAY = 1001


class Connection:
    """One socket, and the channels it is listening to."""

    def __init__(self, websocket: WebSocket, user: User) -> None:
        self.websocket = websocket
        self.user = user
        self.channels: set[str] = set()

    async def deliver(self, channel: str, payload: dict[str, Any]) -> None:
        await self.websocket.send_json({"channel": channel, **payload})

    async def send(self, payload: dict[str, Any]) -> None:
        await self.websocket.send_json(payload)


async def _authorise(session: AsyncSession, user: User, channel: str) -> bool:
    """A channel name is a claim, not a permission."""
    kind, _, target_id = channel.partition(":")
    if not target_id:
        return False

    if kind == "conversation":
        from app.modules.messages.service import participant_row

        return await participant_row(session, target_id, user.id) is not None

    if kind == "climb":
        from app.modules.climbs.models import Climb
        from app.modules.climbs.service import can_view

        climb = await session.get(Climb, target_id)
        return climb is not None and await can_view(session, climb, user)

    return False


async def _resolve_user(session: AsyncSession, token: str | None) -> User | None:
    if not token:
        return None
    try:
        user_id = decode_access_token(token)
    except (TokenInvalid, TokenExpired):
        return None
    user = await session.get(User, user_id)
    return user if user is not None and user.is_active else None


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: str | None = Query(None, description="Access token. Browsers cannot set headers here."),
) -> None:
    if not settings.ws_enabled:
        await websocket.close(code=CLOSE_POLICY_VIOLATION, reason="realtime is disabled")
        return

    header = websocket.headers.get("authorization", "")
    if not token and header.lower().startswith("bearer "):
        token = header.split(" ", 1)[1].strip()

    async with SessionFactory() as session:
        user = await _resolve_user(session, token)
        if user is None:
            await websocket.close(code=CLOSE_POLICY_VIOLATION, reason="unauthenticated")
            return

        await websocket.accept()
        connection = Connection(websocket, user)
        # A session cap forces a reconnect so an idle socket cannot pin an
        # instance overnight. The client reconnects invisibly.
        deadline = asyncio.get_running_loop().time() + settings.ws_max_session_seconds

        try:
            await connection.send({"type": "ready", "userId": user.id})
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    await connection.send({"type": "reconnect", "reason": "session_expired"})
                    await websocket.close(code=CLOSE_GOING_AWAY)
                    return

                try:
                    message = await asyncio.wait_for(
                        websocket.receive_json(),
                        timeout=min(settings.ws_heartbeat_seconds, remaining),
                    )
                except TimeoutError:
                    await connection.send({"type": "ping"})
                    continue

                await _handle(session, connection, message)
        except WebSocketDisconnect:
            pass
        except Exception:  # pragma: no cover - transport level
            log.exception("websocket failed")
        finally:
            hub.drop(connection)


async def _handle(session: AsyncSession, connection: Connection, message: dict) -> None:
    action = message.get("action")
    channel = message.get("channel", "")

    if action == "subscribe":
        if not await _authorise(session, connection.user, channel):
            await connection.send({"type": "error", "code": "forbidden", "channel": channel})
            return
        hub.subscribe(channel, connection)
        connection.channels.add(channel)
        await connection.send({"type": "subscribed", "channel": channel})

    elif action == "unsubscribe":
        hub.unsubscribe(channel, connection)
        connection.channels.discard(channel)
        await connection.send({"type": "unsubscribed", "channel": channel})

    elif action == "pong":
        return

    else:
        await connection.send({"type": "error", "code": "unknown_action"})
