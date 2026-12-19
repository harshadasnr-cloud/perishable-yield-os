"""Guarded bootstrap of the isolated local demo database through Phase 1B.

This runner uses only LOCAL_DEMO_MIGRATION_DATABASE_URL. It never loads dotenv,
never falls back to DATABASE_URL, and only targets loopback PostgreSQL
perishable_yield_os_demo. The connected Alembic session independently verifies
the target, current role, PostGIS, empty application schema, and privileges
before running the fixed revision target 1b01c0ffee03.
"""

from __future__ import annotations

import argparse
import asyncio
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine


DEMO_DATABASE = "perishable_yield_os_demo"
BOOTSTRAP_REVISION = "1b01c0ffee03"


def validated_url() -> str:
    raw_url = os.environ.get("LOCAL_DEMO_MIGRATION_DATABASE_URL")
    if not raw_url:
        raise SystemExit("Set LOCAL_DEMO_MIGRATION_DATABASE_URL explicitly; no fallback is permitted.")
    try:
        url = make_url(raw_url)
    except Exception:
        raise SystemExit("Local demo bootstrap URL is invalid.") from None
    if (
        url.drivername != "postgresql+asyncpg"
        or url.database != DEMO_DATABASE
        or url.host not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise SystemExit(
            "Refusing bootstrap: target must be loopback PostgreSQL perishable_yield_os_demo."
        )
    return raw_url


async def verify_result(raw_url: str) -> dict[str, object]:
    engine = create_async_engine(
        raw_url,
        pool_pre_ping=False,
        connect_args={"timeout": 5, "command_timeout": 10},
    )
    try:
        async with engine.connect() as connection:
            async with connection.begin():
                await connection.execute(text("SET TRANSACTION READ ONLY"))
                if (await connection.execute(text("SHOW transaction_read_only"))).scalar_one() != "on":
                    raise RuntimeError("Post-bootstrap read-only verification failed.")
                database, current_user = (
                    await connection.execute(text("SELECT current_database(), current_user"))
                ).one()
                if database != DEMO_DATABASE or not current_user:
                    raise RuntimeError("Post-bootstrap connection identity verification failed.")
                revisions = list(
                    (await connection.execute(
                        text("SELECT version_num FROM public.alembic_version")
                    )).scalars().all()
                )
                postgis = (
                    await connection.execute(
                        text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
                    )
                ).scalar_one_or_none()
                required_tables = (
                    "users",
                    "consumers",
                    "stores",
                    "reservations",
                    "user_email_aliases",
                    "auth_email_otp_challenges",
                    "auth_email_outbox",
                    "auth_email_otp_active_email_claims",
                    "auth_rate_limit_events",
                )
                missing_tables = [
                    table for table in required_tables
                    if (await connection.execute(
                        text("SELECT to_regclass(:table_name)"),
                        {"table_name": f"public.{table}"},
                    )).scalar_one_or_none() is None
                ]
                if revisions != [BOOTSTRAP_REVISION] or not postgis or missing_tables:
                    raise RuntimeError("Post-bootstrap schema verification failed.")
                return {
                    "database": database,
                    "revision": revisions[0],
                    "postgis_version": postgis,
                    "required_table_count": len(required_tables),
                    "missing_tables": missing_tables,
                    "current_user_verified": True,
                }
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help=f"Apply the fixed migration chain through {BOOTSTRAP_REVISION} after strict connected-session preflight.",
    )
    args = parser.parse_args()
    if not args.apply:
        raise SystemExit("No changes made. Explicit --apply is required for the approved bootstrap.")

    raw_url = validated_url()
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    config = Config(os.path.join(backend_dir, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(backend_dir, "app", "database", "migrations"))
    config.set_main_option("sqlalchemy.url", raw_url.replace("%", "%%"))
    config.attributes["local_demo_bootstrap_only"] = True
    try:
        command.upgrade(config, BOOTSTRAP_REVISION)
        result = asyncio.run(verify_result(raw_url))
    except (SQLAlchemyError, RuntimeError):
        raise SystemExit(
            "Local demo bootstrap or postflight failed. No seed was run; inspect database state read-only before retrying."
        ) from None
    print(
        "Verified local demo bootstrap: "
        f"database={result['database']}, revision={result['revision']}, "
        f"PostGIS={result['postgis_version']}, "
        f"required Phase 1B/core tables={result['required_table_count']}; "
        "connected role verified (name withheld)."
    )


if __name__ == "__main__":
    main()
