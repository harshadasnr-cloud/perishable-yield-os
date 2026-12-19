"""Bootstrap target guards tested without opening database connections."""

import pytest

from scripts.bootstrap_local_demo import validated_url


def test_bootstrap_requires_explicit_target(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LOCAL_DEMO_MIGRATION_DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="no fallback"):
        validated_url()


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://demo:synthetic@127.0.0.1:5432/perishable_yield_os",
        "postgresql+asyncpg://demo:synthetic@192.168.1.8:5432/perishable_yield_os_demo",
        "postgresql://demo:synthetic@localhost:5432/perishable_yield_os_demo",
    ],
)
def test_bootstrap_refuses_wrong_database_host_or_driver(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    monkeypatch.setenv("LOCAL_DEMO_MIGRATION_DATABASE_URL", url)
    with pytest.raises(SystemExit, match="Refusing bootstrap"):
        validated_url()


def test_bootstrap_accepts_only_loopback_demo_database(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgresql+asyncpg://demo:synthetic@127.0.0.1:5432/perishable_yield_os_demo"
    monkeypatch.setenv("LOCAL_DEMO_MIGRATION_DATABASE_URL", url)
    assert validated_url() == url
