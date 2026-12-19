"""Local synthetic backend launcher guards; these tests never connect to PostgreSQL."""

from uuid import UUID
from types import SimpleNamespace
import sys

import pytest

from scripts.run_local_demo_backend import (
    DEMO_DB_NAME,
    LOCAL_KEY_ID,
    SYNTHETIC_CONSUMER_MARKER,
    validate_local_environment,
    make_local_settings,
    server_address,
)
import scripts.run_local_demo_backend as local_backend


DEMO_ID = "00000000-0000-4000-8000-000000000123"
SAFE_ENV = {
    "APP_ENV": "development",
    "LOCAL_SYNTHETIC_TRUST_ENABLED": "true",
    "LOCAL_DEMO_DATABASE_URL": f"postgresql+asyncpg://demo:synthetic@127.0.0.1:5432/{DEMO_DB_NAME}",
    "CUSTOMER_DEMO_AUTH_ENABLED": "true",
    "CUSTOMER_DEMO_CONSUMER_ID": DEMO_ID,
}


@pytest.mark.parametrize("environment", ["staging", "production", "test", ""])
def test_local_launcher_rejects_non_development_environment(environment: str) -> None:
    values = {**SAFE_ENV, "APP_ENV": environment}
    with pytest.raises(SystemExit, match="APP_ENV=development"):
        validate_local_environment(values)


@pytest.mark.parametrize(
    "updates",
    [
        {"LOCAL_SYNTHETIC_TRUST_ENABLED": "false"},
        {"CUSTOMER_DEMO_AUTH_ENABLED": "false"},
        {"LOCAL_DEMO_DATABASE_URL": "postgresql+asyncpg://demo:synthetic@127.0.0.1:5432/perishable_yield_os"},
        {"LOCAL_DEMO_DATABASE_URL": "postgresql://demo:synthetic@127.0.0.1:5432/perishable_yield_os_demo"},
        {"LOCAL_DEMO_DATABASE_URL": "postgresql+asyncpg://demo:synthetic@192.168.1.5:5432/perishable_yield_os_demo"},
        {"CUSTOMER_DEMO_CONSUMER_ID": "not-a-uuid"},
    ],
)
def test_local_launcher_rejects_missing_or_unsafe_configuration(updates: dict[str, str]) -> None:
    with pytest.raises(SystemExit):
        validate_local_environment({**SAFE_ENV, **updates})


def test_local_launcher_requires_explicit_settings_and_exact_demo_database() -> None:
    url, consumer_id = validate_local_environment(SAFE_ENV)
    assert UUID(str(consumer_id)) == UUID(DEMO_ID)
    settings = make_local_settings(url, consumer_id)
    assert settings.app_env == "development"
    assert settings.customer_demo_auth_enabled is True
    assert settings.customer_demo_consumer_id == DEMO_ID
    assert settings.email_hmac_key_id == LOCAL_KEY_ID
    assert settings.redis_enabled is False


def test_synthetic_customer_fixture_is_marked_non_personal() -> None:
    assert SYNTHETIC_CONSUMER_MARKER == "synthetic-local-demo-customer"


def test_normal_startup_binds_loopback_and_default_port() -> None:
    assert server_address(phone=False, port=8000) == ("127.0.0.1", 8000)


def test_phone_mode_binds_lan_and_preserves_requested_port() -> None:
    assert server_address(phone=True, port=8123) == ("0.0.0.0", 8123)


@pytest.mark.parametrize(
    ("argv", "expected_host", "expected_port"),
    [([], "127.0.0.1", 8000), (["--phone", "--port", "8123"], "0.0.0.0", 8123)],
)
def test_main_delegates_event_loop_once_to_uvicorn(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    expected_host: str,
    expected_port: int,
) -> None:
    calls: dict[str, object] = {}
    fake_uvicorn = SimpleNamespace(
        run=lambda app, **options: calls.update(app=app, **options)
    )
    application = object()
    monkeypatch.setattr(local_backend, "build_local_app", lambda: application)
    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)

    local_backend.main(argv)

    assert calls == {
        "app": application,
        "host": expected_host,
        "port": expected_port,
        "log_level": "info",
        "access_log": False,
    }
