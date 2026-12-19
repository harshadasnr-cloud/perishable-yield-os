"""Run the API only against the isolated local demo database.

This launcher deliberately does not read .env and does not use DATABASE_URL.
It uses clearly synthetic in-memory key material and a local-only keyring
manifest. It is not an independent production trust source, and it does not
authorize identity creation. Production/staging must use the normal fail-closed
application entrypoint and real external trust providers.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import uuid
from contextlib import asynccontextmanager
from collections.abc import Mapping
from typing import Any

from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.security import hash_password
from app.core.identity_email import (
    EmailHmacKeyringManifest,
    validate_email_hmac_keyring_startup,
)


DEMO_DB_NAME = "perishable_yield_os_demo"
DEMO_SCHEMA_REVISIONS = {"1c34a11c0001", "202612170001"}
LOCAL_KEY_ID = "local_demo_v1"
LOCAL_KEY_REF = "khaalinahi/local-demo-email-hmac@1"

# Deliberately public, synthetic values. They must never be reused outside the
# throwaway local demo database. The local launcher permits at most one
# merchant test account so the same synthetic key can be used across restarts.
SYNTHETIC_EMAIL_HMAC_KEY = b"KhaaliNahi local demo HMAC key only 2026"
SYNTHETIC_EMAIL_ENCRYPTION_KEY_HEX = "4c" * 32
SYNTHETIC_JWT_KEY = "KhaaliNahi local demo JWT signing key only 2026"
SYNTHETIC_CONSUMER_MARKER = "synthetic-local-demo-customer"
SYNTHETIC_CONSUMER_PHONE_HMAC = hashlib.sha256(b"khaalinahi-local-demo-only").hexdigest()


def validate_local_environment(environ: Mapping[str, str]) -> tuple[str, uuid.UUID]:
    """Require explicit development-only switches and a synthetic Consumer ID."""
    if environ.get("APP_ENV") != "development":
        raise SystemExit("Local demo backend requires APP_ENV=development explicitly.")
    if environ.get("LOCAL_SYNTHETIC_TRUST_ENABLED", "").lower() != "true":
        raise SystemExit("Set LOCAL_SYNTHETIC_TRUST_ENABLED=true to opt into local-only synthetic trust.")
    raw_url = environ.get("LOCAL_DEMO_DATABASE_URL")
    if not raw_url:
        raise SystemExit("Set LOCAL_DEMO_DATABASE_URL explicitly; DATABASE_URL is never used.")
    try:
        parsed = make_url(raw_url)
    except Exception:
        raise SystemExit("LOCAL_DEMO_DATABASE_URL is invalid.") from None
    if (
        parsed.drivername != "postgresql+asyncpg"
        or parsed.database != DEMO_DB_NAME
        or parsed.host not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise SystemExit("Refusing local startup: target must be loopback PostgreSQL perishable_yield_os_demo.")
    if environ.get("CUSTOMER_DEMO_AUTH_ENABLED", "").lower() != "true":
        raise SystemExit("Set CUSTOMER_DEMO_AUTH_ENABLED=true for the seeded local demo Consumer.")
    raw_consumer_id = environ.get("CUSTOMER_DEMO_CONSUMER_ID")
    try:
        consumer_id = uuid.UUID(raw_consumer_id or "")
    except (ValueError, TypeError):
        raise SystemExit("CUSTOMER_DEMO_CONSUMER_ID must identify the seeded synthetic Consumer.") from None
    demo_email = environ.get("CUSTOMER_DEMO_LOGIN_EMAIL", "").strip().lower()
    demo_password = environ.get("CUSTOMER_DEMO_LOGIN_PASSWORD", "")
    if bool(demo_email) != bool(demo_password):
        raise SystemExit("Set both CUSTOMER_DEMO_LOGIN_EMAIL and CUSTOMER_DEMO_LOGIN_PASSWORD, or leave both unset.")
    if demo_email and ("@" not in demo_email or len(demo_password) < 12):
        raise SystemExit("Demo login requires a valid email and a password of at least 12 characters.")
    return raw_url, consumer_id


def make_local_settings(raw_url: str, consumer_id: uuid.UUID, environ: Mapping[str, str] | None = None) -> Settings:
    """Build settings from explicit local inputs; no dotenv file is loaded."""
    environ = os.environ if environ is None else environ
    demo_password = environ.get("CUSTOMER_DEMO_LOGIN_PASSWORD", "")
    return Settings(
        _env_file=None,
        app_env="development",
        debug=False,
        log_level="INFO",
        api_host="127.0.0.1",
        api_port=8000,
        cors_origins=(
            "http://localhost:8081,http://127.0.0.1:8081,"
            "http://localhost:19006,http://127.0.0.1:19006,"
            "http://localhost:19007,http://127.0.0.1:19007"
        ),
        database_url=SecretStr(raw_url),
        postgres_host="127.0.0.1",
        postgres_port=5432,
        postgres_db=DEMO_DB_NAME,
        postgres_user=None,
        postgres_password=None,
        db_pool_size=5,
        db_max_overflow=5,
        db_connect_timeout_seconds=5,
        redis_enabled=False,
        redis_url=None,
        jwt_secret=SecretStr(SYNTHETIC_JWT_KEY),
        jwt_access_token_expire_minutes=30,
        customer_demo_auth_enabled=True,
        customer_demo_consumer_id=str(consumer_id),
        customer_demo_login_email=environ.get("CUSTOMER_DEMO_LOGIN_EMAIL", "").strip().lower() or None,
        customer_demo_login_password_hash=(
            SecretStr(hash_password(demo_password)) if demo_password else None
        ),
        email_hmac_secret=SecretStr(SYNTHETIC_EMAIL_HMAC_KEY.decode("ascii")),
        email_encryption_key=SecretStr(SYNTHETIC_EMAIL_ENCRYPTION_KEY_HEX),
        email_hmac_key_id=LOCAL_KEY_ID,
        email_hmac_accepted_key_ids=LOCAL_KEY_ID,
        email_hmac_keyring_revision="local-synthetic-r1",
        email_hmac_keyring_version_refs=json.dumps({LOCAL_KEY_ID: LOCAL_KEY_REF}),
    )


class LocalSyntheticSecretVersionProvider:
    """Resolve one pinned, public synthetic key for local development only."""

    def resolve(self, immutable_reference: str) -> SecretStr | None:
        if immutable_reference != LOCAL_KEY_REF:
            return None
        return SecretStr(SYNTHETIC_EMAIL_HMAC_KEY.decode("ascii"))


class LocalSyntheticManifestProvider:
    """Non-production metadata provider; explicitly not an authenticated authority."""

    def get_manifest(self) -> EmailHmacKeyringManifest:
        return EmailHmacKeyringManifest(
            revision="local-synthetic-r1",
            active_key_id=LOCAL_KEY_ID,
            accepted_key_ids=(LOCAL_KEY_ID,),
            version_references={LOCAL_KEY_ID: LOCAL_KEY_REF},
        )


async def preflight_demo_database(raw_url: str, consumer_id: uuid.UUID) -> None:
    """Read-only database/schema/fixture checks before serving requests."""
    engine = create_async_engine(
        raw_url,
        pool_pre_ping=False,
        connect_args={"timeout": 5, "command_timeout": 10},
    )
    try:
        async with engine.connect() as connection:
            async with connection.begin():
                await connection.execute(text("SET TRANSACTION READ ONLY"))
                database = (await connection.execute(text("SELECT current_database()"))).scalar_one()
                revisions = list(
                    (await connection.execute(text("SELECT version_num FROM public.alembic_version")))
                    .scalars()
                    .all()
                )
                postgis = (
                    await connection.execute(
                        text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
                    )
                ).scalar_one_or_none()
                user_count = (
                    await connection.execute(text("SELECT count(*) FROM public.users"))
                ).scalar_one()
                consumer = (
                    await connection.execute(
                        text(
                            "SELECT status, user_id, pseudo_id, phone_hmac "
                            "FROM public.consumers WHERE id = :consumer_id"
                        ),
                        {"consumer_id": consumer_id},
                    )
                ).one_or_none()
                if database != DEMO_DB_NAME:
                    raise SystemExit("Local backend preflight refused the connected database.")
                if len(revisions) != 1 or revisions[0] not in DEMO_SCHEMA_REVISIONS:
                    raise SystemExit("Local demo database schema revision is not supported by this backend.")
                if not postgis:
                    raise SystemExit("PostGIS is required in the local demo database.")
                if user_count > 1:
                    raise SystemExit(
                        "Local demo startup supports at most one merchant test account."
                    )
                if (
                    consumer is None
                    or consumer.status != "active"
                    or consumer.user_id is not None
                    or consumer.pseudo_id != SYNTHETIC_CONSUMER_MARKER
                    or not hmac.compare_digest(consumer.phone_hmac, SYNTHETIC_CONSUMER_PHONE_HMAC)
                ):
                    raise SystemExit("Configured local demo Consumer is unavailable or not the synthetic fixture.")
    except SQLAlchemyError:
        raise SystemExit("Local demo database preflight failed; no application requests were served.") from None
    finally:
        await engine.dispose()


def _disable_dotenv_before_main_import() -> None:
    """Prevent main.py's module-level ASGI app from reading a dotenv file."""
    from pydantic_settings import BaseSettings

    original_init = BaseSettings.__init__

    def no_dotenv(self: BaseSettings, *args: Any, **kwargs: Any) -> None:
        kwargs.pop("_env_file", None)
        original_init(self, *args, _env_file=None, **kwargs)

    BaseSettings.__init__ = no_dotenv


def server_address(phone: bool, port: int) -> tuple[str, int]:
    """Resolve safe local bind defaults and explicit phone/LAN mode."""
    if not 1 <= port <= 65535:
        raise SystemExit("Port must be between 1 and 65535.")
    return ("0.0.0.0" if phone else "127.0.0.1", port)


def build_local_app(environ: Mapping[str, str] | None = None):
    """Build the development-only API; all async startup runs under Uvicorn."""
    selected_environment = os.environ if environ is None else environ
    raw_url, consumer_id = validate_local_environment(selected_environment)
    settings = make_local_settings(raw_url, consumer_id, selected_environment)
    secret_provider = LocalSyntheticSecretVersionProvider()
    manifest_provider = LocalSyntheticManifestProvider()
    # Fail before any database connection if local synthetic keyring setup is invalid.
    validate_email_hmac_keyring_startup(settings, secret_provider, manifest_provider)
    _disable_dotenv_before_main_import()
    from app.main import create_app

    application = create_app(
        settings,
        secret_version_provider=secret_provider,
        keyring_manifest_provider=manifest_provider,
    )

    app_lifespan = application.router.lifespan_context

    @asynccontextmanager
    async def local_demo_lifespan(app):
        # Runs within Uvicorn's event loop; no nested asyncio.run is needed.
        await preflight_demo_database(raw_url, consumer_id)
        async with app_lifespan(app):
            yield

    application.router.lifespan_context = local_demo_lifespan
    application.state.local_trust_mode = "synthetic-development-only"
    application.state.identity_creation_enabled = False
    application.state.local_server_database = DEMO_DB_NAME
    return application


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--phone",
        action="store_true",
        help="Bind to 0.0.0.0 for a phone on the same private Wi-Fi; do not use on public networks.",
    )
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    host, port = server_address(args.phone, args.port)
    application = build_local_app()

    import uvicorn

    # Uvicorn is the sole event-loop owner. Its ASGI lifespan performs the
    # read-only database preflight before serving requests.
    uvicorn.run(application, host=host, port=port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()
