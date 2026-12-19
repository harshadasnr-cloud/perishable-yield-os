"""Explicit additive push-device migration for the isolated local demo DB.

Never reads .env or DATABASE_URL. Requires a read-only preflight, the exact
loopback database and revision, and --apply before invoking Alembic.
"""

import argparse
import asyncio
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

DEMO_DB = "perishable_yield_os_demo"
PARENT_REVISION = "1c34a11c0001"
TARGET_REVISION = "202612170001"


def validate_url(raw: str | None) -> str:
    if not raw:
        raise SystemExit("Set LOCAL_DEMO_PUSH_MIGRATION_DATABASE_URL explicitly; no fallback is permitted.")
    try:
        url = make_url(raw)
    except Exception:
        raise SystemExit("Local demo push migration URL is invalid.") from None
    if (url.drivername != "postgresql+asyncpg" or url.database != DEMO_DB
            or url.host not in {"localhost", "127.0.0.1", "::1"}):
        raise SystemExit("Refusing migration: target must be loopback PostgreSQL perishable_yield_os_demo.")
    return raw


async def preflight(raw: str) -> None:
    engine = create_async_engine(raw, pool_pre_ping=False, connect_args={"timeout": 5, "command_timeout": 10})
    try:
        async with engine.connect() as connection:
            async with connection.begin():
                await connection.execute(text("SET TRANSACTION READ ONLY"))
                database = (await connection.execute(text("SELECT current_database()"))).scalar_one()
                revisions = list((await connection.execute(
                    text("SELECT version_num FROM public.alembic_version")
                )).scalars().all())
                postgis = (await connection.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
                )).scalar_one_or_none()
                exists = (await connection.execute(
                    text("SELECT to_regclass('public.consumer_push_devices')")
                )).scalar_one_or_none()
                if database != DEMO_DB or revisions != [PARENT_REVISION] or not postgis or exists is not None:
                    raise SystemExit("Refusing migration: expected the unmodified local demo schema at revision 1c34a11c0001 with PostGIS.")
    except SQLAlchemyError:
        raise SystemExit("Local demo push migration preflight failed; no migration was started.") from None
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Apply only the additive push-device table migration.")
    args = parser.parse_args()
    raw = validate_url(os.environ.get("LOCAL_DEMO_PUSH_MIGRATION_DATABASE_URL"))
    asyncio.run(preflight(raw))
    if not args.apply:
        print("Preflight passed. No migration was run; use --apply only when ready.")
        return
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", raw.replace("%", "%%"))
    config.attributes["local_demo_push_migration_only"] = True
    try:
        command.upgrade(config, TARGET_REVISION)
    except SQLAlchemyError:
        raise SystemExit("Push-device migration failed; inspect the local demo DB revision read-only before retrying.") from None


if __name__ == "__main__":
    main()
