"""FastAPI application entrypoint and lifecycle management."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.dependencies import get_app_settings, get_redis_manager
from app.api.v1.health import build_liveness_response
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.redis import OptionalRedisManager
from app.database.session import DatabaseManager
from app.schemas.health import HealthResponse

OPENAPI_TAGS = [
    {
        "name": "Health",
        "description": "Service liveness and PostgreSQL/PostGIS readiness diagnostics.",
    }
]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Application factory creating a configured FastAPI instance."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)

    db_manager = DatabaseManager(resolved_settings)
    redis_manager = OptionalRedisManager(resolved_settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        application.state.db_manager.init_engine()
        await application.state.redis_manager.startup()
        try:
            yield
        finally:
            await application.state.redis_manager.shutdown()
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
