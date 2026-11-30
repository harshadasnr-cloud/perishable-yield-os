"""Shared fixtures for FastAPI health and infrastructure tests."""

from collections.abc import AsyncIterator

from httpx import ASGITransport, AsyncClient
import pytest

from app.core.config import Settings
from app.main import create_app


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
