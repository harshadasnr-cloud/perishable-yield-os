"""Optional Redis lifecycle and non-blocking health inspection."""

from dataclasses import dataclass
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RedisHealthStatus:
    """Represents non-fatal Redis availability status."""

    configured: bool
    enabled: bool
    connected: bool
    status: str
    detail: str | None = None


class OptionalRedisManager:
    """Manages an optional Redis client without ever failing app startup."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Redis | None = None

    @property
    def is_enabled(self) -> bool:
        """Return True only when Redis is explicitly enabled and has a URL."""
        return bool(
            self._settings.redis_enabled
            and self._settings.redis_url is not None
            and self._settings.redis_url.get_secret_value().strip()
        )

    async def startup(self) -> None:
        """Initialize Redis client lazily if enabled; swallow connectivity errors."""
        if not self.is_enabled:
            logger.info("Redis is disabled or not configured; continuing without Redis.")
            return

        assert self._settings.redis_url is not None
        try:
            self._client = Redis.from_url(
                self._settings.redis_url.get_secret_value(),
                socket_connect_timeout=self._settings.redis_connect_timeout_seconds,
                socket_timeout=self._settings.redis_connect_timeout_seconds,
                decode_responses=True,
            )
            await self._client.ping()
            logger.info("Optional Redis connection established.")
        except (RedisError, OSError) as exc:
            logger.warning("Optional Redis unavailable at startup (%s); continuing.", type(exc).__name__)
            await self.shutdown()

    async def shutdown(self) -> None:
        """Close the optional Redis client if initialized."""
        if self._client is not None:
            try:
                await self._client.aclose()
            except (RedisError, OSError):
                pass
            finally:
                self._client = None

    async def check_health(self) -> RedisHealthStatus:
        """Inspect optional Redis connectivity safely without raising exceptions."""
        has_url = bool(
            self._settings.redis_url is not None
            and self._settings.redis_url.get_secret_value().strip()
        )
        if not self._settings.redis_enabled:
            return RedisHealthStatus(
                configured=has_url,
                enabled=False,
                connected=False,
                status="disabled",
                detail="Redis is optional and disabled via REDIS_ENABLED=false.",
            )
        if not has_url:
            return RedisHealthStatus(
                configured=False,
                enabled=True,
                connected=False,
                status="not_configured",
                detail="REDIS_URL is not set.",
            )

        assert self._settings.redis_url is not None
        client = self._client
        ephemeral_client = False
        try:
            if client is None:
                client = Redis.from_url(
                    self._settings.redis_url.get_secret_value(),
                    socket_connect_timeout=self._settings.redis_connect_timeout_seconds,
                    socket_timeout=self._settings.redis_connect_timeout_seconds,
                    decode_responses=True,
                )
                ephemeral_client = True
            await client.ping()
            return RedisHealthStatus(
                configured=True,
                enabled=True,
                connected=True,
                status="connected",
            )
        except (RedisError, OSError) as exc:
            return RedisHealthStatus(
                configured=True,
                enabled=True,
                connected=False,
                status="unavailable_optional",
                detail=f"Optional Redis unreachable ({type(exc).__name__}).",
            )
        finally:
            if ephemeral_client and client is not None:
                try:
                    await client.aclose()
                except (RedisError, OSError):
                    pass
