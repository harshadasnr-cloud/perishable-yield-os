"""Shared fixtures for FastAPI health and infrastructure tests."""

from collections.abc import AsyncIterator
import asyncio
import ipaddress
import os
from pathlib import Path

from httpx import ASGITransport, AsyncClient
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.main import create_app

PHASE1B_TEST_DATABASE_NAME = "perishable_yield_os_test"


@pytest.fixture(scope="session")
def phase1b_test_database_url() -> str:
    """Require the explicit isolated loopback test database; never fall back."""
    raw_url = os.environ.get("PHASE1B_TEST_DATABASE_URL")
    if not raw_url:
        pytest.fail(
            "PHASE1B_TEST_DATABASE_URL is required for PostgreSQL schema tests; "
            "DATABASE_URL and .env are never used as fallback."
        )
    try:
        parsed = make_url(raw_url)
    except Exception:
        pytest.fail("PHASE1B_TEST_DATABASE_URL is not a valid SQLAlchemy URL.")
    if parsed.drivername != "postgresql+asyncpg":
        pytest.fail("PHASE1B_TEST_DATABASE_URL must use postgresql+asyncpg.")
    if parsed.database != PHASE1B_TEST_DATABASE_NAME:
        pytest.fail(
            "Schema tests require database perishable_yield_os_test; refusing to connect."
        )
    if parsed.host not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Schema tests require a loopback PostgreSQL host; refusing to connect.")
    return raw_url


@pytest.fixture(scope="session")
def phase1b_migrated_test_database(phase1b_test_database_url: str) -> str:
    """Verify the target database before applying migrations to the isolated test DB."""
    async def preflight() -> None:
        engine = create_async_engine(
            phase1b_test_database_url,
            echo=False,
            pool_pre_ping=False,
            connect_args={"timeout": 5, "command_timeout": 10},
        )
        try:
            async with engine.connect() as conn:
                await conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                read_only = (await conn.execute(text("SHOW transaction_read_only"))).scalar_one()
                actual_database = (await conn.execute(text("SELECT current_database()"))).scalar_one()
                server_address = (await conn.execute(text("SELECT inet_server_addr()::text"))).scalar_one_or_none()
                if (
                    read_only != "on"
                    or actual_database != PHASE1B_TEST_DATABASE_NAME
                    or server_address is None
                    or not ipaddress.ip_address(server_address).is_loopback
                ):
                    pytest.fail("Test database preflight failed; no migration was run.")
                has_postgis = (await conn.execute(
                    text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'postgis')")
                )).scalar_one()
                if not has_postgis:
                    pytest.fail(
                        "The isolated test database needs PostGIS enabled before schema migration tests."
                    )
                await conn.rollback()
        finally:
            await engine.dispose()

    asyncio.run(preflight())

    # Alembic receives only the already-validated, test-only URL. Escaping percent
    # signs prevents ConfigParser interpolation from changing URL-encoded passwords.
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_ini = backend_dir / "alembic.ini"
    config = Config(str(alembic_ini))
    config.set_main_option(
        "script_location",
        str((backend_dir / "app" / "database" / "migrations").resolve()),
    )
    config.set_main_option("sqlalchemy.url", phase1b_test_database_url.replace("%", "%%"))
    config.attributes["phase1b_test_database_only"] = True
    command.upgrade(config, "head")
    return phase1b_test_database_url


@pytest.fixture
def test_settings() -> Settings:
    """Create isolated test settings with no hardcoded DB secrets and Redis disabled."""
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=None,
        postgres_db=None,
        postgres_user=None,
        postgres_password=None,
        redis_enabled=False,
        redis_url=None,
    )


@pytest.fixture
async def async_client(test_settings: Settings) -> AsyncIterator[AsyncClient]:
    """Provide an HTTPX AsyncClient wired to a fresh FastAPI test app."""
    app = create_app(settings=test_settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
