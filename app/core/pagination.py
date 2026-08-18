"""Cursor pagination, in the one envelope every list endpoint uses.

Keyset on (created_at, id) rather than an offset — with an offset, rows
inserted while a user scrolls push items down a page and they see duplicates.
"""

import base64
import json
from datetime import datetime
from typing import Annotated, Any

from fastapi import Query
from pydantic import BaseModel

Limit = Annotated[int, Query(ge=1, le=50)]


class Page[T](BaseModel):
    data: list[T]
    nextCursor: str | None = None


def encode_cursor(created_at: datetime, id_: str) -> str:
    raw = json.dumps({"t": created_at.isoformat(), "i": id_}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[datetime, str] | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        obj: dict[str, Any] = json.loads(base64.urlsafe_b64decode(padded))
        return datetime.fromisoformat(obj["t"]), str(obj["i"])
    except Exception:
        # A malformed cursor means "start from the beginning" rather than a 400 —
        # the client is never expected to construct or repair one.
        return None
