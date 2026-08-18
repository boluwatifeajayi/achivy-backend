import time

import pytest

from app.core.errors import TokenInvalid
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    new_id,
    verify_password,
)


def test_password_round_trip():
    hashed = hash_password("correct horse battery")

    assert hashed != "correct horse battery"
    assert verify_password("correct horse battery", hashed)
    assert not verify_password("wrong", hashed)


def test_access_token_round_trip():
    token, expires_in = create_access_token("u_123")

    assert expires_in == 900
    assert decode_access_token(token) == "u_123"


def test_tampered_token_is_rejected():
    token, _ = create_access_token("u_123")

    with pytest.raises(TokenInvalid):
        decode_access_token(token[:-2] + "xx")


def test_ids_are_time_ordered():
    """UUIDv7 sorts by creation, which keeps index inserts sequential."""
    first = new_id()
    time.sleep(0.005)
    second = new_id()

    assert first < second


def test_refresh_token_stores_only_a_hash():
    raw, hashed = generate_refresh_token()

    assert raw.startswith("rt_")
    assert hashed == hash_token(raw)
    assert raw not in hashed
