"""Test harness.

Every test runs inside a transaction that is rolled back afterwards, so tests
share one database and still cannot see each other's writes.

Note the plain assignments rather than setdefault: docker compose loads .env
into the container environment, so setdefault would silently keep the
development values and the "memory" adapters would quietly hit real containers.
"""

import os

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

os.environ["APP_ENV"] = "test"
os.environ["STORAGE_BACKEND"] = "memory"
os.environ["EMAIL_BACKEND"] = "console"
os.environ["PUSH_BACKEND"] = "console"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"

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
async def session(engine):
    """A session on a connection whose outer transaction is rolled back."""
    connection = await engine.connect()
    transaction = await connection.begin()
    factory = async_sessionmaker(bind=connection, expire_on_commit=False)
    async with factory() as db:
        yield db
    await transaction.rollback()
    await connection.close()


@pytest.fixture
async def client(session):
    from app.main import app

    async def _override():
        yield session

    app.dependency_overrides[get_session] = _override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
