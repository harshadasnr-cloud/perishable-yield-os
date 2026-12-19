"""Tests for root /health, /api/v1/health*, OpenAPI, and optional Redis behavior."""

from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
import json
import pytest

from app.core.config import Settings
from app.core.identity_email import EmailHmacKeyringManifest
from app.database.session import DatabaseHealthStatus
from app.main import create_app


TEST_KEY = "synthetic-health-key-b-not-production"
TEST_REFS = {"key-a": "health/key@101", "key-b": "health/key@202"}


class SyntheticSecretProvider:
    def resolve(self, immutable_reference: str) -> SecretStr | None:
        values = {
            TEST_REFS["key-a"]: SecretStr("synthetic-health-key-a-not-production"),
            TEST_REFS["key-b"]: SecretStr(TEST_KEY),
        }
        return values.get(immutable_reference)


class SyntheticManifestProvider:
    def get_manifest(self) -> EmailHmacKeyringManifest:
        return EmailHmacKeyringManifest(
            revision="health-test-r1",
            active_key_id="key-b",
            accepted_key_ids=("key-a", "key-b"),
            version_references=TEST_REFS,
        )


def keyring_test_settings(base: Settings) -> Settings:
    return Settings(
        _env_file=None,
        app_env=base.app_env,
        email_hmac_secret=SecretStr(TEST_KEY),
        email_hmac_key_id="key-b",
        email_hmac_accepted_key_ids="key-a,key-b",
        email_hmac_keyring_revision="health-test-r1",
        email_hmac_keyring_version_refs=json.dumps(TEST_REFS),
    )


@pytest.mark.asyncio
async def test_root_health_returns_ok_without_redis(async_client: AsyncClient) -> None:
    response = await async_client.get("/health")
    assert response.status_code == 200

    body = response.json()
    assert body["status"] == "ok"
    assert body["api_v1_prefix"] == "/api/v1"
    assert body["environment"] == "test"
    assert body["redis"]["optional"] is True
    assert body["redis"]["status"] == "disabled"


@pytest.mark.asyncio
async def test_v1_health_and_liveness_endpoints(async_client: AsyncClient) -> None:
    for path in ("/api/v1/health", "/api/v1/health/live"):
        response = await async_client.get(path)
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["redis"]["optional"] is True


@pytest.mark.asyncio
async def test_openapi_and_swagger_docs_configured(async_client: AsyncClient) -> None:
    docs_response = await async_client.get("/docs")
    assert docs_response.status_code == 200

    openapi_response = await async_client.get("/openapi.json")
    assert openapi_response.status_code == 200

    schema = openapi_response.json()
    assert schema["info"]["title"] == "India Real-Time Perishable Yield & Hyperlocal Proximity OS"
    assert "/health" in schema["paths"]
    assert "/api/v1/health" in schema["paths"]
    assert "/api/v1/health/live" in schema["paths"]
    assert "/api/v1/health/ready" in schema["paths"]


@pytest.mark.asyncio
async def test_readiness_returns_503_when_database_not_configured(async_client: AsyncClient) -> None:
    response = await async_client.get("/api/v1/health/ready")
    assert response.status_code == 503

    body = response.json()
    assert body["status"] == "degraded"
    assert body["dependencies"]["database"]["status"] == "not_configured"
    assert body["dependencies"]["redis"]["optional"] is True


@pytest.mark.asyncio
async def test_readiness_returns_200_when_db_connected_and_redis_disabled(
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    app = create_app(
        settings=keyring_test_settings(test_settings),
        secret_version_provider=SyntheticSecretProvider(),
        keyring_manifest_provider=SyntheticManifestProvider(),
    )

    async def fake_db_health() -> DatabaseHealthStatus:
        return DatabaseHealthStatus(
            configured=True,
            connected=True,
            postgis_available=True,
            status="connected",
            postgresql_version="18.6",
            postgis_version="3.6.2",
            target="localhost:5432/perishable_yield_os",
        )

    monkeypatch.setattr(app.state.db_manager, "check_health", fake_db_health)

    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/api/v1/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["dependencies"]["database"]["connected"] is True
    assert body["dependencies"]["database"]["postgresql_version"] == "18.6"
    assert body["dependencies"]["database"]["postgis_available"] is True
    assert body["dependencies"]["database"]["postgis_version"] == "3.6.2"
    assert body["dependencies"]["database"]["target"] == "localhost:5432/perishable_yield_os"
    assert body["dependencies"]["redis"]["status"] == "disabled"
    assert body["dependencies"]["identity_keyring"]["status"] == "validated"


@pytest.mark.asyncio
async def test_startup_and_health_succeed_when_enabled_redis_is_unreachable() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        redis_enabled=True,
        redis_url=SecretStr("redis://127.0.0.1:6399/0"),
        redis_connect_timeout_seconds=0.1,
    )
    app = create_app(settings=settings)
    await app.state.redis_manager.startup()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["redis"]["optional"] is True
        assert body["redis"]["connected"] is False
        assert body["redis"]["status"] == "unavailable_optional"
    finally:
        await app.state.redis_manager.shutdown()
