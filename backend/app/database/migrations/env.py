"""Async Alembic migration environment with PostGIS/GeoAlchemy2 support."""

import asyncio
import ipaddress
from logging.config import fileConfig

from alembic import context
from geoalchemy2 import alembic_helpers
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.database.base import Base

import app.models  # Register all SQLAlchemy models



config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _resolve_database_url() -> str:
    """Resolve database URL from Alembic override or shared application settings."""
    configured_url = config.get_main_option("sqlalchemy.url")
    if configured_url:
        return configured_url

    env_url = get_settings().get_async_database_url()
    if not env_url:
        raise RuntimeError(
            "Database URL is not configured (or still uses placeholder values). "
            "Set POSTGRES_* or DATABASE_URL in the project-root .env before running Alembic."
        )
    return env_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = _resolve_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=alembic_helpers.include_object,
        process_revision_directives=alembic_helpers.writer,
        render_item=alembic_helpers.render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Execute migrations against an active synchronous connection."""
    if config.attributes.get("phase1b_test_database_only"):
        database_name, server_address = connection.execute(
            text("SELECT current_database(), inet_server_addr()::text")
        ).one()
        if (
            database_name != "perishable_yield_os_test"
            or server_address is None
            or not ipaddress.ip_address(server_address).is_loopback
        ):
            raise RuntimeError("Phase 1B test migration connection is not the isolated loopback test database.")
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=alembic_helpers.include_object,
        process_revision_directives=alembic_helpers.writer,
        render_item=alembic_helpers.render_item,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' mode using an async SQLAlchemy engine.

    Creates the engine directly from the resolved URL so URL-encoded ``%``
    characters in passwords never encounter ConfigParser interpolation.
    """
    connectable = create_async_engine(
        _resolve_database_url(),
        poolclass=pool.NullPool,
    )

    try:
        async with connectable.connect() as connection:
            if config.attributes.get("local_demo_bootstrap_only"):
                # Hold a session lock across preflight and migration. Run all
                # preflight reads in an explicitly read-only transaction.
                await connection.execute(
                    text("SELECT pg_advisory_lock(:lock_key)"),
                    {"lock_key": 5436228939109903945},
                )
                await connection.commit()
                async with connection.begin():
                    await connection.execute(text("SET TRANSACTION READ ONLY"))
                    read_only = (await connection.execute(
                        text("SHOW transaction_read_only")
                    )).scalar_one()
                    if read_only != "on":
                        raise RuntimeError("Local demo bootstrap read-only verification failed.")
                    current_database, current_user, current_schema = (
                        await connection.execute(
                            text("SELECT current_database(), current_user, current_schema()")
                        )
                    ).one()
                    if (
                        current_database != "perishable_yield_os_demo"
                        or not current_user
                        or current_schema != "public"
                    ):
                        raise RuntimeError("Local demo bootstrap connection identity validation failed.")
                    has_revision_table = (
                        await connection.execute(
                            text("SELECT to_regclass('public.alembic_version') IS NOT NULL")
                        )
                    ).scalar_one()
                    if has_revision_table:
                        raise RuntimeError("Local demo bootstrap requires no existing Alembic revision table.")
                    postgis = (
                        await connection.execute(
                            text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
                        )
                    ).scalar_one_or_none()
                    if not postgis:
                        raise RuntimeError("Local demo bootstrap requires PostGIS installed in the target database.")
                    app_relation_count = (
                        await connection.execute(
                            text(
                                "SELECT count(*) FROM pg_class AS c "
                                "JOIN pg_namespace AS n ON n.oid = c.relnamespace "
                                "WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','S','f') "
                                "AND NOT EXISTS (SELECT 1 FROM pg_depend AS d "
                                "JOIN pg_extension AS e ON e.oid = d.refobjid "
                                "WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid "
                                "AND d.refclassid = 'pg_extension'::regclass AND d.deptype = 'e')"
                            )
                        )
                    ).scalar_one()
                    if app_relation_count:
                        raise RuntimeError("Local demo bootstrap found pre-existing non-extension schema objects.")
                    can_create = (
                        await connection.execute(
                            text(
                                "SELECT has_database_privilege(current_user, current_database(), 'CREATE'), "
                                "has_schema_privilege(current_user, 'public', 'CREATE')"
                            )
                        )
                    ).one()
                    if can_create != (True, True):
                        raise RuntimeError("Local demo bootstrap role lacks required database/schema CREATE privileges.")
                    uuid_function_available = (
                        await connection.execute(
                            text("SELECT to_regprocedure('gen_random_uuid()') IS NOT NULL")
                        )
                    ).scalar_one()
                    if not uuid_function_available:
                        raise RuntimeError("Local demo bootstrap requires gen_random_uuid() to be available.")
                # This is still the exact connection checked above; its
                # session-level lock remains held through this migration run.
                await connection.run_sync(do_run_migrations)
            elif config.attributes.get("local_demo_migration_only"):
                # Recheck the already-bootstrapped target on the exact
                # connection Alembic uses for the demo-only 1C migration.
                await connection.execute(
                    text("SELECT pg_advisory_lock(:lock_key)"),
                    {"lock_key": 5436228939109903945},
                )
                current_database = (await connection.execute(
                    text("SELECT current_database()")
                )).scalar_one()
                revisions = list((await connection.execute(
                    text("SELECT version_num FROM public.alembic_version")
                )).scalars().all())
                postgis = (await connection.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
                )).scalar_one_or_none()
                if current_database != "perishable_yield_os_demo":
                    raise RuntimeError("Local demo migration target validation failed.")
                if revisions != ["1b01c0ffee03"]:
                    raise RuntimeError("Local demo migration parent revision validation failed.")
                if not postgis:
                    raise RuntimeError("Local demo migration PostGIS preflight failed.")
                await connection.commit()
                await connection.run_sync(do_run_migrations)
            elif config.attributes.get("local_demo_push_migration_only"):
                await connection.execute(
                    text("SELECT pg_advisory_lock(:lock_key)"),
                    {"lock_key": 5436228939109903945},
                )
                database = (await connection.execute(text("SELECT current_database()"))).scalar_one()
                revisions = list((await connection.execute(
                    text("SELECT version_num FROM public.alembic_version")
                )).scalars().all())
                postgis = (await connection.execute(
                    text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
                )).scalar_one_or_none()
                push_table = (await connection.execute(
                    text("SELECT to_regclass('public.consumer_push_devices')")
                )).scalar_one_or_none()
                if database != "perishable_yield_os_demo" or revisions != ["1c34a11c0001"]:
                    raise RuntimeError("Local demo push migration target/revision validation failed.")
                if not postgis or push_table is not None:
                    raise RuntimeError("Local demo push migration schema preflight failed.")
                await connection.commit()
                await connection.run_sync(do_run_migrations)
            else:
                # Preserve the standard Alembic behavior for other callers.
                await connection.run_sync(do_run_migrations)
    finally:
        await connectable.dispose()


def run_migrations_online() -> None:
    """Entrypoint for online Alembic migrations."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
