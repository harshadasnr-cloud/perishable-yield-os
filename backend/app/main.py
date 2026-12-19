"""FastAPI application entrypoint and lifecycle management."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import asyncio
import logging

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.dependencies import get_app_settings, get_redis_manager
from app.api.v1.health import build_liveness_response
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.identity_email import (
    EmailHmacKeyring,
    EmailHmacKeyringConfigurationError,
    EmailHmacKeyringManifestProvider,
    SecretVersionProvider,
    validate_email_hmac_keyring_startup,
)
from app.core.logging import configure_logging
from app.core.redis import OptionalRedisManager
from app.database.session import DatabaseManager
from app.services.booking_maintenance import expire_due_bookings
from app.schemas.health import HealthResponse

OPENAPI_TAGS = [
    {
        "name": "Health",
        "description": "Service liveness and PostgreSQL/PostGIS readiness diagnostics.",
    }
]
logger = logging.getLogger(__name__)


async def _booking_expiry_worker(db_manager: DatabaseManager) -> None:
    """Run bounded booking-hold expiry batches without exposing record data."""
    while True:
        await asyncio.sleep(30)
        generator = db_manager.get_session()
        try:
            session = await anext(generator)
            async with session.begin():
                dining_count, movie_count = await expire_due_bookings(session, batch_size=100)
            if dining_count or movie_count:
                logger.info("Expired pending booking holds (dining=%d movies=%d).", dining_count, movie_count)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Booking hold expiry pass failed (%s).", type(exc).__name__)
        finally:
            await generator.aclose()


def create_app(
    settings: Settings | None = None,
    *,
    secret_version_provider: SecretVersionProvider | None = None,
    keyring_manifest_provider: EmailHmacKeyringManifestProvider | None = None,
) -> FastAPI:
    """Application factory creating a configured FastAPI instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    db_manager = DatabaseManager(resolved_settings)
    redis_manager = OptionalRedisManager(resolved_settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.identity_keyring_validated = False
        application.state.email_hmac_keyring = None
        if secret_version_provider is None or keyring_manifest_provider is None:
            raise EmailHmacKeyringConfigurationError(
                "Email identity keyring startup providers are not configured."
            )

        # Validate before initializing infrastructure or yielding control to the
        # ASGI server, so an invalid keyring cannot serve application requests.
        keyring: EmailHmacKeyring = validate_email_hmac_keyring_startup(
            resolved_settings, secret_version_provider, keyring_manifest_provider
        )
        application.state.email_hmac_keyring = keyring
        application.state.identity_keyring_validated = True

        db_initialized = False
        redis_started = False
        booking_expiry_task: asyncio.Task[None] | None = None
        try:
            application.state.db_manager.init_engine()
            db_initialized = True
            await application.state.redis_manager.startup()
            redis_started = True
            if application.state.db_manager.is_configured:
                booking_expiry_task = asyncio.create_task(
                    _booking_expiry_worker(application.state.db_manager),
                    name="booking-hold-expiry",
                )
            yield
        finally:
            application.state.identity_keyring_validated = False
            application.state.email_hmac_keyring = None
            if booking_expiry_task is not None:
                booking_expiry_task.cancel()
                try:
                    await booking_expiry_task
                except asyncio.CancelledError:
                    pass
            if redis_started:
                await application.state.redis_manager.shutdown()
            if db_initialized:
                await application.state.db_manager.dispose()

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description=(
            "Enterprise-grade AI-native API for real-time perishable yield optimization "
            "and hyperlocal proximity flash offers across India."
        ),
        docs_url=resolved_settings.docs_url,
        redoc_url=resolved_settings.redoc_url,
        openapi_url=resolved_settings.openapi_url,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )

    application.state.settings = resolved_settings
    application.state.db_manager = db_manager
    application.state.redis_manager = redis_manager
    application.state.identity_keyring_validated = False
    application.state.email_hmac_keyring = None
    application.state.identity_keyring_provider_configured = (
        secret_version_provider is not None and keyring_manifest_provider is not None
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get(
        "/health",
        response_model=HealthResponse,
        tags=["Health"],
        summary="Root health check",
        description="Lightweight root health endpoint returning service metadata and optional Redis status.",
    )
    async def root_health(
        app_settings: Settings = Depends(get_app_settings),
        app_redis_manager: OptionalRedisManager = Depends(get_redis_manager),
    ) -> HealthResponse:
        """Return root application liveness response."""
        return await build_liveness_response(app_settings, app_redis_manager)

    application.include_router(api_v1_router, prefix=resolved_settings.api_v1_prefix)
    return application


app = create_app()
