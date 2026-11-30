"""Shared FastAPI request dependencies."""

from collections.abc import AsyncGenerator

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.redis import OptionalRedisManager
from app.database.session import DatabaseManager


def get_app_settings(request: Request) -> Settings:
    """Return Settings bound to the FastAPI application state."""
    return request.app.state.settings


def get_db_manager(request: Request) -> DatabaseManager:
    """Return DatabaseManager bound to the FastAPI application state."""
    return request.app.state.db_manager


def get_redis_manager(request: Request) -> OptionalRedisManager:
    """Return OptionalRedisManager bound to the FastAPI application state."""
    return request.app.state.redis_manager


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """Yield a request-scoped AsyncSession from the application DatabaseManager."""
    db_manager: DatabaseManager = request.app.state.db_manager
    try:
        async for session in db_manager.get_session():
            yield session
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
