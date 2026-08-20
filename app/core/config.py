"""Application settings.

Every value is read from the environment. In production the whole env file is
mounted as a single Secret Manager secret at /secrets/env — see
docs/access-and-secrets.md for why one secret rather than nine.
"""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Later files win. /secrets/env is the production mount; .env.dev is
        # committed development config; .env is a local, gitignored override.
        env_file=("/secrets/env", ".env.dev", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -- application ------------------------------------------------------
    app_env: Literal["local", "test", "production"] = "local"
    app_name: str = "achivy-api"
    api_base_url: str = "http://localhost:8080"
    log_level: str = "INFO"
    log_format: Literal["console", "json"] = "console"
    enable_api_docs: bool = True
    cors_allowed_origins: str = ""

    # -- security ---------------------------------------------------------
    jwt_secret_key: str = "change-me"
    jwt_algorithm: str = "HS256"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_days: int = 60
    password_reset_ttl_minutes: int = 60
    password_min_length: int = 8
    contact_match_hash_salt: str = ""

    # -- database ---------------------------------------------------------
    database_url: str = "postgresql+asyncpg://achivy:achivy@localhost:5432/achivy"
    database_url_sync: str = "postgresql+psycopg://achivy:achivy@localhost:5432/achivy"
    db_pool_size: int = 3
    db_max_overflow: int = 2
    db_pool_recycle_seconds: int = 300
    db_echo: bool = False

    # -- cache / idempotency ---------------------------------------------
    cache_backend: Literal["memory", "redis"] = "memory"
    rate_limit_backend: Literal["memory", "redis"] = "memory"
    idempotency_backend: Literal["postgres", "redis"] = "postgres"
    redis_url: str = ""
    redis_key_prefix: str = "achivy"
    rate_limit_enabled: bool = True
    idempotency_ttl_hours: int = 24

    # -- media ------------------------------------------------------------
    storage_backend: Literal["gcs", "memory"] = "gcs"
    gcs_media_bucket: str = "achivy-media"
    gcs_api_endpoint: str = ""  # set locally -> fake-gcs-server; empty -> real GCS
    google_cloud_project: str = "achivy-local"
    media_cdn_base_url: str = "http://localhost:4443/achivy-media"
    media_allowed_hosts: str = "localhost:4443,storage.googleapis.com"
    media_max_avatar_mb: int = 8
    media_max_proof_mb: int = 12
    avatar_size_px: int = 512
    avatar_thumb_px: int = 128
    proof_max_edge_px: int = 1440
    proof_jpeg_quality: int = 80
    # Proof photos are visible for two months. The bucket lifecycle rule
    # deletes the objects a couple of days later — see LIFECYCLE_GRACE_DAYS —
    # so the reference is always gone before the file is.
    proof_retention_days: int = 60
    # Uploaded-but-never-saved media is swept after this. A GCS lifecycle
    # rule on tmp/ is the backstop if the job stops running.
    media_orphan_sweep_minutes: int = 60

    # -- email ------------------------------------------------------------
    email_backend: Literal["smtp", "console"] = "smtp"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = False
    email_from: str = "Achivy <hello@achivy.test>"
    # Applied as a Reply-To header. Empty means transactional mail does
    # not invite a reply, and the copy adjusts to match.
    email_reply_to: str = ""
    # Staging safety valve: send every message to one inbox instead of to real
    # people. Empty in production.
    email_sandbox_redirect: str = ""
    password_reset_link_template: str = "achivy://reset-password?token={token}"

    # -- social sign-in ---------------------------------------------------
    # Native flows verify against the provider's public JWKS, so there is no
    # client secret here. Empty values mean the endpoint reports 501 rather
    # than pretending to work.
    apple_bundle_id: str = ""
    apple_team_id: str = ""
    google_oauth_ios_client_id: str = ""
    google_oauth_android_client_id: str = ""
    google_oauth_web_client_id: str = ""

    # -- push (no sending in development) ---------------------------------
    push_backend: Literal["console", "expo"] = "console"
    push_enabled: bool = False
    # Sent in the user's own evening, not on a UTC schedule.
    streak_risk_push_local_hour: int = 20
    # A nudge in the user's own morning when the day's list is empty.
    morning_nudge_local_hour: int = 9
    # Never nudge an account that stopped using the app; a daily push into a
    # dead inbox is spam, and it is the fastest way to get reported.
    morning_nudge_dormant_after_days: int = 30
    # Mid-morning reminder for a list that has been set but not started.
    # A window rather than an instant: the tick runs every 30 minutes and
    # cannot land on 10:30 exactly in every timezone, including the ones
    # offset by 45 minutes.
    pending_reminder_from_hour: float = 10.5
    pending_reminder_until_hour: float = 11.5
    expo_access_token: str = ""
    expo_push_api_url: str = "https://exp.host/--/api/v2/push/send"
    expo_push_receipt_url: str = "https://exp.host/--/api/v2/push/getPushNotificationReceipts"

    # -- realtime ---------------------------------------------------------
    realtime_mode: Literal["poll", "ws"] = "poll"
    ws_enabled: bool = False
    # Forces a reconnect so an idle socket cannot pin a Cloud Run instance
    # overnight. The client reconnects invisibly.
    ws_max_session_seconds: int = 900
    ws_path: str = "/v1/ws"
    ws_heartbeat_seconds: int = 30
    ws_pubsub_backend: Literal["memory", "redis"] = "memory"
    # Returned to the client so the poll cadence is server-controlled.
    poll_interval_seconds_chat: int = 4
    poll_interval_seconds_default: int = 30

    # -- observability ----------------------------------------------------
    # Declared and documented; the SDK is wired when the DSN is real.
    sentry_dsn: str = ""
    sentry_environment: str = "local"
    sentry_traces_sample_rate: float = 0.0

    # -- misc -------------------------------------------------------------
    default_timezone: str = "UTC"
    internal_job_token: str = ""
    # Cloud Scheduler's identity. Empty means OIDC is not accepted and only
    # the shared token works, which is the local and CI case.
    internal_job_service_account: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    @property
    def allowed_media_hosts(self) -> list[str]:
        return [h.strip() for h in self.media_allowed_hosts.split(",") if h.strip()]

    @property
    def is_local(self) -> bool:
        return self.app_env in ("local", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
