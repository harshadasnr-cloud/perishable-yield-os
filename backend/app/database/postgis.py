"""GeoAlchemy2 and PostGIS spatial configuration helpers."""

from dataclasses import dataclass

from geoalchemy2 import Geography
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

DEFAULT_SRID = 4326


@dataclass(frozen=True)
class PostGISMetadata:
    """Version and availability details retrieved from PostGIS."""

    available: bool
    version: str | None = None
    full_version: str | None = None


def geography_point_column(*, nullable: bool = False, spatial_index: bool = True) -> Geography:
    """Return a standardized WGS84 (SRID 4326) GeoAlchemy2 Geography Point type."""
    return Geography(
        geometry_type="POINT",
        srid=DEFAULT_SRID,
        spatial_index=spatial_index,
        nullable=nullable,
    )


async def fetch_postgis_metadata(conn: AsyncConnection) -> PostGISMetadata:
    """Query PostGIS version functions on an active async connection."""
    try:
        version_result = await conn.execute(text("SELECT PostGIS_Version()"))
        version = version_result.scalar_one_or_none()
    except SQLAlchemyError:
        return PostGISMetadata(available=False)

    full_version: str | None = None
    try:
        full_result = await conn.execute(text("SELECT PostGIS_Full_Version()"))
        full_version = full_result.scalar_one_or_none()
    except SQLAlchemyError:
        full_version = None

    return PostGISMetadata(
        available=bool(version),
        version=version,
        full_version=full_version,
    )
