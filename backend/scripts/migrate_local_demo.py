"""Safely preflight or explicitly upgrade the isolated local demo database.

This script never reads .env, never falls back to DATABASE_URL, and never
targets a database other than loopback perishable_yield_os_demo. The migration
is not run unless --apply is supplied and the database is exactly at the
approved Phase 1B parent revision.
"""

import argparse
import asyncio
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine


DEMO_DB_NAME = "perishable_yield_os_demo"
EXPECTED_PARENT_REVISION = "1b01c0ffee03"
TARGET_REVISION = "1c34a11c0001"


def validate_target_url(raw_url: str | None) -> str:
    """Require a private, loopback-only URL for the named demo database."""
    if not raw_url:
        raise SystemExit("Set LOCAL_DEMO_MIGRATION_DATABASE_URL explicitly; no fallback is permitted.")
    try:
        parsed = make_url(raw_url)
    except Exception:
        raise SystemExit("Local demo migration URL is invalid.") from None
    if (
        parsed.drivername != "postgresql+asyncpg"
        or parsed.database != DEMO_DB_NAME
        or parsed.host not in {"localhost", "127.0.0.1", "::1"}
    ):
        raise SystemExit("Refusing migration: target must be loopback PostgreSQL perishable_yield_os_demo.")
    return raw_url


async def preflight(raw_url: str) -> None:
    """Read-only checks that must pass before a migration can be invoked."""
    engine = create_async_engine(
        raw_url,
        pool_pre_ping=False,
        connect_args={"timeout": 5, "command_timeout": 10},
    )
    try:
        async with engine.connect() as connection:
            current_database = (await connection.execute(text("SELECT current_database()"))).scalar_one()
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
            if current_database != DEMO_DB_NAME:
                raise SystemExit("Refusing migration: connected database name does not match the demo target.")
            if revisions != [EXPECTED_PARENT_REVISION]:
                raise SystemExit(
                    "Refusing migration: demo database must be at Alembic revision 1b01c0ffee03."
                )
            if not postgis:
                raise SystemExit("Refusing migration: PostGIS is not installed in the demo database.")
    except SQLAlchemyError:
        raise SystemExit("Local demo migration preflight failed; no migration was started.") from None
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply revision 1c34a11c0001 after the read-only target/revision/PostGIS preflight.",
    )
    args = parser.parse_args()
    raw_url = validate_target_url(os.environ.get("LOCAL_DEMO_MIGRATION_DATABASE_URL"))
    asyncio.run(preflight(raw_url))
    if not args.apply:
        print("Preflight passed. No migration was run; use --apply only after explicit approval.")
        return

    # Override sqlalchemy.url directly so Alembic does not load project
    # settings or .env. Doubling percent signs prevents ConfigParser URL issues.
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", raw_url.replace("%", "%%"))
    config.attributes["local_demo_migration_only"] = True
    try:
        command.upgrade(config, TARGET_REVISION)
    except SQLAlchemyError:
        raise SystemExit(
            "Local demo migration attempt failed; inspect the database revision read-only before retrying."
        ) from None


if __name__ == "__main__":
    main()
