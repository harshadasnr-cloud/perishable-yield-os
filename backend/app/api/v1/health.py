"""Health and readiness endpoints for root and /api/v1 routes."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse

from app.api.dependencies import get_app_settings, get_db_manager, get_redis_manager
from app.core.config import Settings
from app.core.redis import OptionalRedisManager
from app.database.session import DatabaseManager
from app.schemas.health import DependencyStatus, HealthResponse, ReadinessResponse

router = APIRouter(prefix="/health", tags=["Health"])


async def build_liveness_response(
    settings: Settings,
    redis_manager: OptionalRedisManager,
) -> HealthResponse:
    """Build non-blocking liveness response without requiring Redis."""
    redis_status = await redis_manager.check_health()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        api_v1_prefix=settings.api_v1_prefix,
        timestamp_utc=datetime.now(UTC),
        redis=DependencyStatus(
            configured=redis_status.configured,
            connected=redis_status.connected,
            status=redis_status.status,
            optional=True,
            detail=redis_status.detail,
        ),
    )


@router.get(
    "",
    response_model=HealthResponse,
    summary="API v1 health check",
    description="Returns service liveness metadata and non-fatal optional Redis status.",
)
async def health_v1(
    settings: Settings = Depends(get_app_settings),
    redis_manager: OptionalRedisManager = Depends(get_redis_manager),
) -> HealthResponse:
    """Return baseline health information under /api/v1/health."""
    return await build_liveness_response(settings, redis_manager)


@router.get(
    "/live",
    response_model=HealthResponse,
    summary="Liveness probe",
    description="Lightweight process liveness probe that succeeds regardless of optional Redis state.",
)
async def health_live(
    settings: Settings = Depends(get_app_settings),
    redis_manager: OptionalRedisManager = Depends(get_redis_manager),
) -> HealthResponse:
    """Return liveness probe response."""
    return await build_liveness_response(settings, redis_manager)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description=(
        "Checks PostgreSQL/PostGIS and email identity keyring startup validation. "
        "Redis is treated as strictly optional and never causes readiness failure."
    ),
    responses={
        status.HTTP_200_OK: {"model": ReadinessResponse},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse},
    },
)
async def health_ready(
    request: Request,
    settings: Settings = Depends(get_app_settings),
    db_manager: DatabaseManager = Depends(get_db_manager),
    redis_manager: OptionalRedisManager = Depends(get_redis_manager),
) -> JSONResponse:
    """Check PostgreSQL + PostGIS readiness; keep Redis strictly optional."""
    db_status = await db_manager.check_health()
    redis_status = await redis_manager.check_health()

    keyring_validated = bool(
        getattr(request.app.state, "identity_keyring_validated", False)
    )
    keyring_provider_configured = bool(
        getattr(request.app.state, "identity_keyring_provider_configured", False)
    )
    overall_ready = (
        db_status.connected and db_status.postgis_available and keyring_validated
    )
    payload = ReadinessResponse(
        status="ready" if overall_ready else "degraded",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp_utc=datetime.now(UTC),
        dependencies={
            "database": DependencyStatus(
                configured=db_status.configured,
                connected=db_status.connected,
                status=db_status.status,
                optional=False,
                postgresql_version=db_status.postgresql_version,
                postgis_available=db_status.postgis_available,
                postgis_version=db_status.postgis_version,
                target=db_status.target,
                detail=db_status.detail,
            ),
            "redis": DependencyStatus(
                configured=redis_status.configured,
                connected=redis_status.connected,
                status=redis_status.status,
                optional=True,
                detail=redis_status.detail,
            ),
            "identity_keyring": DependencyStatus(
                configured=keyring_provider_configured,
                connected=keyring_validated,
                status="validated" if keyring_validated else (
                    "not_validated" if keyring_provider_configured else "not_configured"
                ),
                optional=False,
                detail=(
                    "Email identity keyring validated."
                    if keyring_validated
                    else "Email identity keyring startup validation is incomplete."
                ),
            ),
        },
    )

    http_status = status.HTTP_200_OK if overall_ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=http_status, content=payload.model_dump(mode="json"))
