"""Application lifecycle tests for fail-closed identity keyring startup."""

import json

from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
import pytest

from app.core.config import Settings
from app.core.identity_email import (
    EmailHmacKeyringConfigurationError,
    EmailHmacKeyringManifest,
)
from app.database.session import DatabaseHealthStatus
from app.main import create_app


KEY_A = "synthetic-lifecycle-key-a-not-production"
KEY_B = "synthetic-lifecycle-key-b-not-production"
REFERENCES = {"key-a": "lifecycle/key@11", "key-b": "lifecycle/key@22"}


class SyntheticSecretProvider:
    def resolve(self, immutable_reference: str) -> SecretStr | None:
        keys = {
            REFERENCES["key-a"]: KEY_A,
            REFERENCES["key-b"]: KEY_B,
        }
        value = keys.get(immutable_reference)
        return SecretStr(value) if value is not None else None


class SyntheticManifestProvider:
    def __init__(self, revision: str = "lifecycle-test-r1") -> None:
        self.revision = revision

    def get_manifest(self) -> EmailHmacKeyringManifest:
        return EmailHmacKeyringManifest(
            revision=self.revision,
            active_key_id="key-b",
            accepted_key_ids=("key-a", "key-b"),
            version_references=REFERENCES,
        )


def make_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        email_hmac_secret=SecretStr(KEY_B),
        email_hmac_key_id="key-b",
        email_hmac_accepted_key_ids="key-a,key-b",
        email_hmac_keyring_revision="lifecycle-test-r1",
        email_hmac_keyring_version_refs=json.dumps(REFERENCES),
    )


@pytest.mark.asyncio
async def test_startup_validates_keyring_before_application_is_ready() -> None:
    app = create_app(
        make_settings(),
        secret_version_provider=SyntheticSecretProvider(),
        keyring_manifest_provider=SyntheticManifestProvider(),
    )
    async with app.router.lifespan_context(app):
        assert app.state.identity_keyring_validated is True
        assert app.state.email_hmac_keyring.active_key_id == "key-b"
    assert app.state.identity_keyring_validated is False
    assert app.state.email_hmac_keyring is None


@pytest.mark.asyncio
async def test_invalid_manifest_fails_startup_before_infrastructure_initialization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(
        make_settings(),
        secret_version_provider=SyntheticSecretProvider(),
        keyring_manifest_provider=SyntheticManifestProvider("different-revision"),
    )

    def unexpected_db_init() -> None:
        raise AssertionError("database initialization must follow keyring validation")

    monkeypatch.setattr(app.state.db_manager, "init_engine", unexpected_db_init)
    with pytest.raises(EmailHmacKeyringConfigurationError, match="deployment manifest"):
        async with app.router.lifespan_context(app):
            pytest.fail("invalid keyring must not enter application lifespan")
    assert app.state.identity_keyring_validated is False
    assert app.state.email_hmac_keyring is None


@pytest.mark.parametrize("missing_provider", ["secret", "manifest", "both"])
@pytest.mark.asyncio
async def test_missing_providers_fail_before_infrastructure_and_keep_readiness_down(
    missing_provider: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret_provider = (
        None if missing_provider in {"secret", "both"} else SyntheticSecretProvider()
    )
    manifest_provider = (
        None if missing_provider in {"manifest", "both"} else SyntheticManifestProvider()
    )
    app = create_app(
        make_settings(),
        secret_version_provider=secret_provider,
        keyring_manifest_provider=manifest_provider,
    )

    def unexpected_db_init() -> None:
        raise AssertionError("database initialization must follow provider validation")

    async def unexpected_redis_startup() -> None:
        raise AssertionError("Redis initialization must follow provider validation")

    async def healthy_database() -> DatabaseHealthStatus:
        return DatabaseHealthStatus(
            configured=True,
            connected=True,
            postgis_available=True,
            status="connected",
            postgresql_version="test",
            postgis_version="test",
            target="test-only",
        )

    monkeypatch.setattr(app.state.db_manager, "init_engine", unexpected_db_init)
    monkeypatch.setattr(app.state.db_manager, "check_health", healthy_database)
    monkeypatch.setattr(app.state.redis_manager, "startup", unexpected_redis_startup)

    with pytest.raises(
        EmailHmacKeyringConfigurationError,
        match="startup providers are not configured",
    ) as error:
        async with app.router.lifespan_context(app):
            pytest.fail("missing providers must prevent application startup")

    assert KEY_A not in str(error.value)
    assert KEY_B not in str(error.value)
    assert app.state.identity_keyring_validated is False
    assert app.state.email_hmac_keyring is None

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["dependencies"]["identity_keyring"]["connected"] is False
    assert KEY_A not in response.text
    assert KEY_B not in response.text


@pytest.mark.asyncio
async def test_readiness_stays_degraded_until_keyring_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(settings=make_settings())

    async def healthy_database() -> DatabaseHealthStatus:
        return DatabaseHealthStatus(
            configured=True,
            connected=True,
            postgis_available=True,
            status="connected",
            postgresql_version="test",
            postgis_version="test",
            target="test-only",
        )

    monkeypatch.setattr(app.state.db_manager, "check_health", healthy_database)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/api/v1/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["dependencies"]["identity_keyring"]["status"] == "not_configured"
    assert body["dependencies"]["identity_keyring"]["connected"] is False
    assert KEY_A not in response.text
    assert KEY_B not in response.text

