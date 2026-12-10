"""Test harness.

Every test runs inside a transaction that is rolled back afterwards, so tests
share one database and still cannot see each other's writes.

Note the plain assignments rather than setdefault: docker compose loads .env
into the container environment, so setdefault would silently keep the
development values and the "memory" adapters would quietly hit real containers.
"""

import os
import re

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# Job endpoint tests must not depend on a developer's ignored env file.
os.environ["INTERNAL_JOB_TOKEN"] = "dev-job-token"
os.environ["APP_ENV"] = "test"
os.environ["STORAGE_BACKEND"] = "memory"
os.environ["EMAIL_BACKEND"] = "console"
os.environ["PUSH_BACKEND"] = "console"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"

import app.models  # noqa: E402,F401  — registers every table on Base.metadata
from app.core.config import settings  # noqa: E402
from app.core.database import Base, get_session  # noqa: E402

TEST_DB_NAME = "achivy_test"
TEST_DB_URL = settings.database_url.rsplit("/", 1)[0] + f"/{TEST_DB_NAME}"


def _ensure_test_database() -> None:
    """CREATE DATABASE is not transactional and has no IF NOT EXISTS."""
    import psycopg

    admin_url = settings.database_url_sync.replace("+psycopg", "")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB_NAME,)
        ).fetchone()
        if not exists:
            conn.execute(f"CREATE DATABASE {TEST_DB_NAME}")


@pytest.fixture(scope="session")
async def engine():
    _ensure_test_database()
    # NullPool: nothing is held between tests, so no connection can outlive
    # the loop it was opened on.
    eng = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest.fixture
async def connection(engine):
    """One connection per test, inside a transaction that is rolled back."""
    conn = await engine.connect()
    transaction = await conn.begin()
    yield conn
    await transaction.rollback()
    await conn.close()


@pytest.fixture
async def session(connection):
    """For tests that read or write the database directly."""
    factory = async_sessionmaker(bind=connection, expire_on_commit=False)
    async with factory() as db:
        yield db


@pytest.fixture
async def client(connection):
    """An HTTP client whose request sessions behave exactly like production.

    Each request gets its own session on a SAVEPOINT: commit on success,
    rollback on exception. Mirroring that matters — a plain "yield the same
    session and never roll back" override hides any bug where a service writes
    something and then raises, because in production that write is discarded.
    """
    from app.main import app

    factory = async_sessionmaker(
        bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
    )

    async def _override():
        async with factory() as db:
            try:
                yield db
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    app.dependency_overrides[get_session] = _override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def outbox():
    """The console mailer accumulates across tests; clear it each time."""
    from app.adapters.email import get_mailer

    mailer = get_mailer()
    mailer.outbox.clear()
    yield mailer.outbox
    mailer.outbox.clear()


@pytest.fixture
def signup_payload():
    def _make(**overrides):
        payload = {
            "email": "maya@hey.com",
            "name": "Maya Okonjo",
            "handle": "mayao",
            "password": "swim-40-laps",
            "agreedToTerms": True,
        }
        payload.update(overrides)
        return payload

    return _make


@pytest.fixture
async def registered(client, signup_payload):
    """A signed-up user plus their live session."""
    response = await client.post("/v1/auth/signup", json=signup_payload())
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "user": body["user"],
        "access": body["accessToken"],
        "refresh": body["refreshToken"],
        "email": signup_payload()["email"],
        "password": signup_payload()["password"],
        "auth": {"Authorization": f"Bearer {body['accessToken']}"},
    }


@pytest.fixture
async def seeded_groups(session):
    """Editorial groups, created through the same specs the seed script uses."""
    from app.modules.groups.models import Group, GroupGoal
    from app.seeds import GROUPS

    for spec in GROUPS:
        session.add(
            Group(
                id=spec["id"],
                name=spec["name"],
                description=spec["description"],
                icon_key=spec["icon_key"],
            )
        )
        goal = spec["goal"]
        session.add(
            GroupGoal(
                group_id=spec["id"],
                label=goal["label"],
                target=goal["target"],
                metric=goal["metric"],
                metric_param=goal.get("metric_param"),
            )
        )
    await session.commit()
    return [spec["id"] for spec in GROUPS]


@pytest.fixture
def delete_account(client, outbox):
    """Deletes an account the way the app does — ask for the emailed code, then
    confirm with it. Returns the confirm response."""

    async def _delete(auth):
        asked = await client.post("/v1/account/delete/code", headers=auth)
        assert asked.status_code == 204, asked.text
        mails = [e for e in outbox if "Confirm deleting" in e.subject]
        code = re.search(r"^(\d{6})$", mails[-1].text, re.MULTILINE).group(1)
        response = await client.post("/v1/account/delete", json={"code": code}, headers=auth)
        assert response.status_code == 204, response.text
        return response

    return _delete
