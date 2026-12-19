"""Isolated security tests for explicitly configured local demo sessions."""

from types import SimpleNamespace
import hashlib
from unittest.mock import AsyncMock
import uuid

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from httpx import ASGITransport, AsyncClient

from app.api.dependencies import get_db_session
from app.api.customer_auth import create_demo_customer_token, get_current_customer
from app.core.config import Settings
from app.core.security import create_access_token
from app.main import create_app
from app.models.consumer import Consumer


def demo_settings(**overrides) -> Settings:
    values = dict(
        _env_file=None,
        app_env="development",
        jwt_secret="synthetic-only-demo-jwt-secret-not-for-deployment",
        jwt_access_token_expire_minutes=30,
        customer_demo_auth_enabled=True,
        customer_demo_consumer_id=str(uuid.UUID(int=1234)),
    )
    values.update(overrides)
    return Settings(**values)


def test_demo_auth_is_off_by_default() -> None:
    settings = Settings(_env_file=None, app_env="development")
    assert settings.customer_demo_auth_enabled is False
    assert settings.customer_demo_consumer_id is None


def test_demo_session_requires_explicit_environment_and_enablement() -> None:
    settings = Settings(
        _env_file=None,
        customer_demo_auth_enabled=True,
        customer_demo_consumer_id=str(uuid.UUID(int=1234)),
        jwt_secret="synthetic-only-demo-jwt-secret-not-for-deployment",
    )
    with pytest.raises(HTTPException) as raised:
        create_demo_customer_token(uuid.UUID(int=1234), settings)
    assert raised.value.status_code == 404


def test_demo_session_is_refused_outside_local_environments() -> None:
    for environment in ("test", "staging", "production"):
        settings = demo_settings(app_env=environment)
        with pytest.raises(HTTPException) as raised:
            create_demo_customer_token(uuid.UUID(int=1234), settings)
        assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_merchant_access_token_cannot_authenticate_customer() -> None:
    settings = demo_settings()
    merchant_token = create_access_token(uuid.UUID(int=1234), settings)
    db = SimpleNamespace(get=AsyncMock())
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=merchant_token)

    with pytest.raises(HTTPException) as raised:
        await get_current_customer(credentials=credentials, db=db, settings=settings)

    assert raised.value.status_code == 401
    db.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_demo_token_loads_only_the_explicitly_configured_consumer() -> None:
    settings = demo_settings()
    consumer_id = uuid.UUID(int=1234)
    consumer = SimpleNamespace(
        id=consumer_id, status="active", user_id=None,
        pseudo_id="synthetic-local-demo-customer",
        phone_hmac=hashlib.sha256(b"khaalinahi-local-demo-only").hexdigest(),
    )
    db = SimpleNamespace(get=AsyncMock(return_value=consumer))
    token, expires = create_demo_customer_token(consumer_id, settings)

    result = await get_current_customer(
        credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
        db=db,
        settings=settings,
    )

    assert result is consumer
    assert 0 < expires <= 3600
    db.get.assert_awaited_once_with(Consumer, consumer_id)


def test_existing_or_linked_consumer_cannot_be_used_as_the_demo_profile() -> None:
    from app.api.customer_auth import is_local_demo_consumer

    existing = SimpleNamespace(
        id=uuid.UUID(int=1234), status="active", user_id=uuid.UUID(int=5),
        pseudo_id="synthetic-local-demo-customer",
        phone_hmac=hashlib.sha256(b"khaalinahi-local-demo-only").hexdigest(),
    )
    assert not is_local_demo_consumer(existing)


@pytest.mark.asyncio
async def test_demo_token_for_different_consumer_fails_before_database_lookup() -> None:
    settings = demo_settings()
    token, _ = create_demo_customer_token(uuid.UUID(int=9999), settings)
    db = SimpleNamespace(get=AsyncMock())

    with pytest.raises(HTTPException) as raised:
        await get_current_customer(
            credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
            db=db,
            settings=settings,
        )

    assert raised.value.status_code == 401
    db.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_demo_login_token_authenticates_real_customer_guard_and_reservation_route() -> None:
    settings = demo_settings()
    consumer_id = uuid.UUID(int=1234)
    consumer = SimpleNamespace(
        id=consumer_id, status="active", user_id=None,
        pseudo_id="synthetic-local-demo-customer",
        phone_hmac=hashlib.sha256(b"khaalinahi-local-demo-only").hexdigest(),
    )

    class FakeSession:
        def __init__(self) -> None:
            self.get_calls = []
            self.execute_calls = 0

        async def get(self, model, item_id):
            self.get_calls.append((model, item_id))
            return consumer if model is Consumer and item_id == consumer_id else None

        async def execute(self, _statement):
            self.execute_calls += 1
            # Stop before booking queries or writes; reaching this point proves
            # the bearer token passed the actual route's customer dependency.
            raise HTTPException(status_code=503, detail="isolated auth test stop")

    db = FakeSession()

    async def override_session():
        yield db

    app = create_app(settings=settings)
    app.dependency_overrides[get_db_session] = override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        login = await client.post("/api/v1/auth/customer/demo-session")
        assert login.status_code == 200
        payload = login.json()
        assert payload["mode"] == "local_demo_only"
        assert payload["token_type"] == "bearer"
        assert payload["customer"]["id"] == str(consumer_id)

        identity = await client.get(
            "/api/v1/auth/customer/me",
            headers={"Authorization": f"Bearer {payload['access_token']}"},
        )
        assert identity.status_code == 200
        assert identity.json()["id"] == str(consumer_id)

        unauthorized = await client.post(
            f"/api/v1/marketplace/offers/{uuid.UUID(int=55)}/reserve",
            headers={"Idempotency-Key": "synthetic-auth-check-01"},
            json={"capacity_window_id": str(uuid.UUID(int=56)), "quantity": 2},
        )
        assert unauthorized.status_code == 401
        assert db.execute_calls == 0

        authenticated = await client.post(
            f"/api/v1/marketplace/offers/{uuid.UUID(int=55)}/reserve",
            headers={
                "Authorization": f"Bearer {payload['access_token']}",
                "Idempotency-Key": "synthetic-auth-check-02",
            },
            json={"capacity_window_id": str(uuid.UUID(int=56)), "quantity": 2},
        )
        assert authenticated.status_code == 503
        assert authenticated.json()["detail"] == "isolated auth test stop"
        assert db.execute_calls == 1
