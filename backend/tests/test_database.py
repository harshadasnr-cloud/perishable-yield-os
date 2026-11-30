"""Tests for async PostgreSQL + asyncpg configuration, pooling, PostGIS, and failure resilience."""

from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db_session
from app.core.config import Settings
from app.database.postgis import DEFAULT_SRID, geography_point_column
from app.database.session import DatabaseHealthStatus, DatabaseManager
from app.main import create_app


def test_database_url_normalizes_to_asyncpg_and_redacts_target() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr("postgresql://perishable_app:dummy-test-pass@localhost:5432/perishable_yield_os"),
    )
    resolved = settings.get_async_database_url()
    assert resolved is not None
    assert resolved.startswith("postgresql+asyncpg://")
    assert settings.get_safe_database_target() == "localhost:5432/perishable_yield_os"
    assert "dummy-test-pass" not in str(settings.get_safe_database_target())


def test_postgres_parts_build_url_encoded_asyncpg_url() -> None:
    settings = Settings(
        _env_file=None,
        postgres_host="localhost",
        postgres_port=5432,
        postgres_db="perishable_yield_os",
        postgres_user="perishable_app",
        postgres_password=SecretStr("p@ss/w#rd?"),
    )
    resolved = settings.get_async_database_url()
    assert resolved == (
        "postgresql+asyncpg://perishable_app:p%40ss%2Fw%23rd%3F"
        "@localhost:5432/perishable_yield_os"
    )
    assert settings.get_safe_database_target() == "localhost:5432/perishable_yield_os"


@pytest.mark.asyncio
async def test_async_engine_pooling_configuration() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr("postgresql+asyncpg://perishable_app:test@localhost:5432/perishable_yield_os"),
        db_pool_size=7,
        db_max_overflow=14,
        db_pool_timeout_seconds=12.0,
        db_pool_recycle_seconds=900,
        db_pool_pre_ping=True,
    )
    manager = DatabaseManager(settings)
    manager.init_engine()
    try:
        assert manager.engine is not None
        assert manager.engine.dialect.name == "postgresql"
        assert manager.engine.dialect.driver == "asyncpg"
        pool = manager.engine.pool
        assert pool.size() == 7
        assert pool._max_overflow == 14
        assert pool._timeout == 12.0
        assert pool._recycle == 900
        assert pool._pre_ping is True
    finally:
        await manager.dispose()


@pytest.mark.asyncio
async def test_app_starts_when_db_unreachable_and_readiness_reports_503_without_secrets() -> None:
    secret_marker = "unit-test-secret-never-leak"
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=SecretStr(
            f"postgresql+asyncpg://perishable_app:{secret_marker}@127.0.0.1:59999/perishable_yield_os"
        ),
        db_connect_timeout_seconds=0.2,
        redis_enabled=False,
    )
    app = create_app(settings=settings)
    app.state.db_manager.init_engine()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            live_resp = await client.get("/health")
            assert live_resp.status_code == 200
            assert live_resp.json()["status"] == "ok"

            ready_resp = await client.get("/api/v1/health/ready")
            assert ready_resp.status_code == 503
            body = ready_resp.json()
            assert body["status"] == "degraded"
            assert body["dependencies"]["database"]["configured"] is True
            assert body["dependencies"]["database"]["connected"] is False
            assert body["dependencies"]["database"]["status"] == "unavailable"
            assert body["dependencies"]["database"]["target"] == "127.0.0.1:59999/perishable_yield_os"
            assert secret_marker not in ready_resp.text
    finally:
        await app.state.db_manager.dispose()


@pytest.mark.asyncio
async def test_readiness_returns_503_when_postgis_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, app_env="test")
    app = create_app(settings=settings)

    async def fake_db_health() -> DatabaseHealthStatus:
        return DatabaseHealthStatus(
            configured=True,
            connected=True,
            postgis_available=False,
            status="postgis_unavailable",
            postgresql_version="18.6",
            postgis_version=None,
            target="localhost:5432/perishable_yield_os",
            detail="Connected to PostgreSQL, but PostGIS extension is not available.",
        )

    monkeypatch.setattr(app.state.db_manager, "check_health", fake_db_health)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/api/v1/health/ready")

    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["database"]["connected"] is True
    assert body["dependencies"]["database"]["postgis_available"] is False
    assert body["dependencies"]["database"]["status"] == "postgis_unavailable"


@pytest.mark.asyncio
async def test_db_session_dependency_returns_503_when_unconfigured() -> None:
    settings = Settings(_env_file=None, app_env="test")
    app = FastAPI()
    app.state.db_manager = DatabaseManager(settings)

    @app.get("/_test-session")
    async def probe(session: AsyncSession = Depends(get_db_session)) -> dict[str, str]:
        return {"session": type(session).__name__}

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/_test-session")

    assert resp.status_code == 503


@pytest.mark.asyncio
async def test_db_session_rolls_back_on_route_exception() -> None:
    rolled_back = False

    class FakeSession:
        async def __aenter__(self) -> "FakeSession":
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def rollback(self) -> None:
            nonlocal rolled_back
            rolled_back = True

    manager = DatabaseManager(Settings(_env_file=None))
    manager._session_factory = lambda: FakeSession()  # type: ignore[assignment]

    gen = manager.get_session()
    session = await anext(gen)
    assert isinstance(session, FakeSession)
    with pytest.raises(ValueError, match="boom"):
        await gen.athrow(ValueError("boom"))
    assert rolled_back is True


def test_geoalchemy2_geography_helper_uses_wgs84_srid() -> None:
    geo_type = geography_point_column()
    assert geo_type.geometry_type == "POINT"
    assert geo_type.srid == DEFAULT_SRID == 4326
    assert geo_type.spatial_index is True


def test_placeholder_database_url_falls_back_to_postgres_parts() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(
            "postgresql+asyncpg://perishable_app:CHANGE_ME_SET_SECURE_PASSWORD_IN_ENV@localhost:5432/perishable_yield_os"
        ),
        postgres_host="localhost",
        postgres_port=5432,
        postgres_db="perishable_yield_os",
        postgres_user="perishable_app",
        postgres_password=SecretStr("real-local-pw%123"),
    )
    resolved = settings.get_async_database_url()
    assert resolved == (
        "postgresql+asyncpg://perishable_app:real-local-pw%25123"
        "@localhost:5432/perishable_yield_os"
    )


def test_placeholder_postgres_password_returns_none() -> None:
    settings = Settings(
        _env_file=None,
        database_url=SecretStr(
            "postgresql+asyncpg://perishable_app:CHANGE_ME_SET_SECURE_PASSWORD_IN_ENV@localhost:5432/perishable_yield_os"
        ),
        postgres_db="perishable_yield_os",
        postgres_user="perishable_app",
        postgres_password=SecretStr("CHANGE_ME_SET_SECURE_PASSWORD_IN_ENV"),
    )
    assert settings.get_async_database_url() is None

