"""Asynchronous PostgreSQL + PostGIS connection, pooling, and health management."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings
from app.database.postgis import fetch_postgis_metadata

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DatabaseHealthStatus:
    """Represents PostgreSQL and PostGIS connectivity status."""

    configured: bool
    connected: bool
    postgis_available: bool
    status: str
    postgresql_version: str | None = None
    postgis_version: str | None = None
    target: str | None = None
    detail: str | None = None


class DatabaseManager:
    """Manages the async SQLAlchemy + asyncpg engine, connection pool, and sessions."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def is_configured(self) -> bool:
        """Return True when a database URL or POSTGRES_* credentials are provided."""
        return self._settings.get_async_database_url() is not None

    @property
    def engine(self) -> AsyncEngine | None:
        """Return initialized async engine if configured."""
        return self._engine

    def init_engine(self) -> None:
        """Create the asyncpg-backed SQLAlchemy engine with pooling (no network I/O)."""
        db_url = self._settings.get_async_database_url()
        if db_url is None:
            logger.info("PostgreSQL credentials not configured; database engine deferred.")
            return

        if self._engine is None:
            self._engine = create_async_engine(
                db_url,
                echo=self._settings.db_echo,
                pool_size=self._settings.db_pool_size,
                max_overflow=self._settings.db_max_overflow,
                pool_timeout=self._settings.db_pool_timeout_seconds,
                pool_recycle=self._settings.db_pool_recycle_seconds,
                pool_pre_ping=self._settings.db_pool_pre_ping,
                pool_use_lifo=True,
                connect_args={
                    "timeout": self._settings.db_connect_timeout_seconds,
                    "server_settings": {
                        "application_name": "perishable_yield_os_api",
                        "timezone": "UTC",
                    },
                },
            )
            self._session_factory = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )
            logger.info(
                "Async PostgreSQL engine initialized for target=%s (pool_size=%s, max_overflow=%s).",
                self._settings.get_safe_database_target(),
                self._settings.db_pool_size,
                self._settings.db_max_overflow,
            )

    async def dispose(self) -> None:
        """Dispose the async engine pool cleanly on shutdown."""
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None

    async def get_session(self) -> AsyncGenerator[AsyncSession, None]:
        """Yield a request-scoped AsyncSession with automatic rollback on failure."""
        if self._session_factory is None:
            self.init_engine()
        if self._session_factory is None:
            raise RuntimeError(
                "Database is not configured. Set DATABASE_URL or POSTGRES_* in environment."
            )
        async with self._session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    async def check_health(self) -> DatabaseHealthStatus:
        """Verify PostgreSQL connectivity and retrieve PostgreSQL + PostGIS versions."""
        target = self._settings.get_safe_database_target()
        if not self.is_configured:
            return DatabaseHealthStatus(
                configured=False,
                connected=False,
                postgis_available=False,
                status="not_configured",
                target=None,
                detail="DATABASE_URL or POSTGRES_* variables are not configured.",
            )

        if self._engine is None:
            self.init_engine()
        assert self._engine is not None

        try:
            async with self._engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                pg_ver_res = await conn.execute(text("SHOW server_version"))
                pg_version = pg_ver_res.scalar_one_or_none()
                postgis = await fetch_postgis_metadata(conn)

            if not postgis.available:
                return DatabaseHealthStatus(
                    configured=True,
                    connected=True,
                    postgis_available=False,
                    status="postgis_unavailable",
                    postgresql_version=pg_version,
                    postgis_version=None,
                    target=target,
                    detail="Connected to PostgreSQL, but PostGIS extension is not available.",
                )

            return DatabaseHealthStatus(
                configured=True,
                connected=True,
                postgis_available=True,
                status="connected",
                postgresql_version=pg_version,
                postgis_version=postgis.version,
                target=target,
            )
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.warning(
                "Database readiness check failed for target=%s (%s).",
                target,
                type(exc).__name__,
            )
            return DatabaseHealthStatus(
                configured=True,
                connected=False,
                postgis_available=False,
                status="unavailable",
                target=target,
                detail=f"PostgreSQL connection check failed ({type(exc).__name__}).",
            )
