"""Alembic environment.

Runs against the SYNC url (psycopg). Neon needs the DIRECT host here, not the
pooled one — PgBouncer in transaction mode breaks some DDL.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.core.database import Base

# Import every module's models so autogenerate sees the full schema.
from app.core.idempotency import IdempotencyKey  # noqa: F401
from app.modules.auth.models import (  # noqa: F401
    OAuthIdentity,
    PasswordResetToken,
    RefreshToken,
)
from app.modules.media.models import MediaObject  # noqa: F401
from app.modules.users.models import PushToken, User, UserSettings  # noqa: F401

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url_sync)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url_sync,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
