"""Local migration target checks; these tests never open a database."""

from pathlib import Path

import pytest

from scripts.migrate_local_demo import validate_target_url


def test_migration_requires_explicit_local_demo_url() -> None:
    with pytest.raises(SystemExit, match="LOCAL_DEMO_MIGRATION_DATABASE_URL"):
        validate_target_url(None)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://demo:synthetic@127.0.0.1:5432/perishable_yield_os",
        "postgresql+asyncpg://demo:synthetic@192.168.1.5:5432/perishable_yield_os_demo",
        "postgresql://demo:synthetic@localhost:5432/perishable_yield_os_demo",
    ],
)
def test_migration_rejects_wrong_database_host_or_driver(url: str) -> None:
    with pytest.raises(SystemExit, match="Refusing migration"):
        validate_target_url(url)


def test_migration_accepts_only_explicit_loopback_demo_target() -> None:
    url = "postgresql+asyncpg://demo:synthetic@localhost:5432/perishable_yield_os_demo"
    assert validate_target_url(url) == url


def test_alembic_rechecks_target_parent_and_postgis_on_migration_connection() -> None:
    source = (Path(__file__).parents[1] / "app/database/migrations/env.py").read_text(encoding="utf-8")
    assert 'config.attributes.get("local_demo_migration_only")' in source
    assert 'current_database != "perishable_yield_os_demo"' in source
    assert 'revisions != ["1b01c0ffee03"]' in source
    assert 'if not postgis:' in source
    assert "pg_advisory_lock(:lock_key)" in source
