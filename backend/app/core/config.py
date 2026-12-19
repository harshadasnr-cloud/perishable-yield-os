"""Modular application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import quote_plus, urlparse

from pydantic import Field, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
_PLACEHOLDER_MARKERS = ("CHANGE_ME", "<URL_ENCODED_PASSWORD>", "<PASSWORD>")


def _contains_placeholder(value: str) -> bool:
    """Return True if a config value still holds a template placeholder."""
    upper = value.upper()
    return any(marker in upper for marker in _PLACEHOLDER_MARKERS)


class Settings(BaseSettings):
    """Typed runtime configuration for the Perishable Yield OS backend.

    All sensitive values must be supplied via environment variables or a local
    ``.env`` file at the project root. No credentials are hardcoded.
    """

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application Metadata
    app_name: str = "India Real-Time Perishable Yield & Hyperlocal Proximity OS"
    app_version: str = "0.1.0"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    debug: bool = False
    log_level: str = "INFO"
    timezone: str = "Asia/Kolkata"
    default_currency: str = "INR"
    default_country_code: str = "IN"

    # FastAPI & OpenAPI
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_v1_prefix: str = "/api/v1"
    docs_url: str = "/docs"
    redoc_url: str = "/redoc"
    openapi_url: str = "/openapi.json"
    cors_origins: str = "http://localhost:3000,http://localhost:8081"

    # PostgreSQL + PostGIS (credentials never hardcoded)
    database_url: SecretStr | None = None
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str | None = None
    postgres_user: str | None = None
    postgres_password: SecretStr | None = None
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)
    db_pool_timeout_seconds: float = Field(default=30.0, gt=0.0)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60)
    db_pool_pre_ping: bool = True
    db_echo: bool = False
    db_connect_timeout_seconds: float = Field(default=5.0, gt=0.0)

    # Redis (explicitly optional; must never block application startup)
    redis_enabled: bool = False
    redis_url: SecretStr | None = None
    redis_connect_timeout_seconds: float = 1.0


    # Authentication and identity security
    jwt_secret: SecretStr | None = None
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(
        default=30,
        ge=5,
        le=1440,
    )
    # Local-only demo auth is tied to a pre-seeded synthetic Consumer. It must
    # never create a User or Consumer and is unavailable in staging/production.
    customer_demo_auth_enabled: bool = False
    customer_demo_consumer_id: str | None = None
    # Optional local-only password login for the one seeded synthetic customer.
    customer_demo_login_email: str | None = None
    customer_demo_login_password_hash: SecretStr | None = None

    email_hmac_secret: SecretStr | None = None
    email_encryption_key: SecretStr | None = None
    # Versioned identity keyring configuration. IDs and revision have no defaults:
    # a deployment must explicitly identify the keys it intends to use.
    email_hmac_key_id: str | None = Field(default=None, min_length=1, max_length=32)
    email_hmac_accepted_key_ids: str | None = None
    # Non-secret release identifier and versioned refs JSON object. Secret
    # material is resolved by a vendor-neutral versioned-secret adapter.
    email_hmac_keyring_revision: str | None = None
    email_hmac_keyring_version_refs: str | None = None
    email_otp_digest_key_id: str = Field(default="v1", min_length=1, max_length=32)
    email_otp_digest_secret: SecretStr | None = None
    email_otp_payload_key_id: str = Field(default="v1", min_length=1, max_length=32)
    email_otp_payload_encryption_key: SecretStr | None = None
    email_otp_expiry_seconds: int = Field(default=300, ge=60, le=900)
    email_otp_max_attempts: int = Field(default=5, ge=1, le=10)
    email_otp_resend_cooldown_seconds: int = Field(default=60, ge=30, le=3600)
    email_otp_requests_per_email_per_15m: int = Field(default=3, ge=1, le=100)
    email_otp_requests_per_ip_per_15m: int = Field(default=20, ge=1, le=500)
    email_otp_verifications_per_ip_per_15m: int = Field(default=30, ge=1, le=1000)
    email_otp_outbox_max_retries: int = Field(default=8, ge=0, le=20)
    email_otp_outbox_backoff_base_seconds: int = Field(default=5, ge=1, le=60)
    email_otp_outbox_backoff_cap_seconds: int = Field(default=300, ge=30, le=3600)
    email_otp_outbox_jitter_percent: int = Field(default=20, ge=0, le=50)
    email_otp_outbox_lease_seconds: int = Field(default=60, ge=15, le=300)
    email_otp_outbox_heartbeat_seconds: int = Field(default=20, ge=5, le=120)
    email_otp_outbox_max_lease_seconds: int = Field(default=120, ge=30, le=600)
    email_otp_provider_timeout_seconds: int = Field(default=15, ge=1, le=120)

    @computed_field
    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def get_async_database_url(self) -> str | None:
        """Resolve an asyncpg SQLAlchemy URL from env vars without hardcoding secrets.

        A non-placeholder ``DATABASE_URL`` takes precedence over ``POSTGRES_*``.
        If ``DATABASE_URL`` is unset or still contains a template placeholder
        (e.g. ``CHANGE_ME_...``), this method safely falls back to assembling the
        URL from ``POSTGRES_USER``, ``POSTGRES_PASSWORD``, ``POSTGRES_HOST``,
        ``POSTGRES_PORT``, and ``POSTGRES_DB`` with proper URL encoding.
        """
        if self.database_url is not None:
            raw_url = self.database_url.get_secret_value().strip()
            if raw_url and not _contains_placeholder(raw_url):
                if raw_url.startswith("postgres://"):
                    return raw_url.replace("postgres://", "postgresql+asyncpg://", 1)
                if raw_url.startswith("postgresql://"):
                    return raw_url.replace("postgresql://", "postgresql+asyncpg://", 1)
                return raw_url

        if self.postgres_db and self.postgres_user and self.postgres_password is not None:
            raw_password = self.postgres_password.get_secret_value()
            if raw_password and not _contains_placeholder(raw_password):
                password = quote_plus(raw_password)
                user = quote_plus(self.postgres_user)
                return (
                    f"postgresql+asyncpg://{user}:{password}"
                    f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
                )
        return None

    def get_safe_database_target(self) -> str | None:
        """Return redacted host:port/database string without any credentials."""
        url = self.get_async_database_url()
        if not url:
            return None
        parsed = urlparse(url)
        host = parsed.hostname or self.postgres_host
        port = parsed.port or self.postgres_port
        database = parsed.path.lstrip("/") or self.postgres_db or ""
        return f"{host}:{port}/{database}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
