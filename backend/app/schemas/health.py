"""Health and readiness response schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DependencyStatus(BaseModel):
    """Status summary for an infrastructure dependency."""

    configured: bool
    connected: bool
    status: str
    optional: bool = False
    postgresql_version: str | None = None
    postgis_available: bool | None = None
    postgis_version: str | None = None
    target: str | None = None
    detail: str | None = None


class HealthResponse(BaseModel):
    """Liveness and baseline application health response."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str
    api_v1_prefix: str
    timestamp_utc: datetime
    redis: DependencyStatus


class ReadinessResponse(BaseModel):
    """Readiness probe evaluating required PostgreSQL/PostGIS and optional Redis."""

    status: Literal["ready", "degraded"]
    service: str
    version: str
    environment: str
    timestamp_utc: datetime
    dependencies: dict[str, DependencyStatus] = Field(default_factory=dict)
