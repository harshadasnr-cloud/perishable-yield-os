"""Explicit, additive synthetic catalog seed for a separate local demo database.

This script never reads the project .env and never falls back to DATABASE_URL.
It does not create schemas or run migrations. The default demo mode only targets
loopback perishable_yield_os_demo. The separate integration mode only targets
loopback perishable_yield_os_test when --integration-test-database is explicit.
"""

import argparse
import asyncio
import hashlib
import ipaddress
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from geoalchemy2.elements import WKTElement
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.capacity import CapacityResource, CapacityWindow
from app.models.consumer import Consumer
from app.models.identity import Merchant, Store
from app.models.movie import Cinema, Movie, MovieSeat, MovieShowtime
from app.models.offer import FlashOffer

DEMO_DB_NAME = "perishable_yield_os_demo"
INTEGRATION_TEST_DB_NAME = "perishable_yield_os_test"
NS = uuid.UUID("bc50f5f7-b2f0-40ca-8d83-909c24bf0936")


def demo_id(name: str) -> uuid.UUID:
    return uuid.uuid5(NS, f"khaalinahi-local-demo:{name}")


def future_dining_windows(
    now: datetime, count: int = 8, key_prefix: str = "dining-window"
) -> list[tuple[uuid.UUID, datetime, datetime]]:
    """Return stable, additive hourly windows rolling forward from the current hour."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if count < 1 or count > 24:
        raise ValueError("count must be between 1 and 24")
    now_utc = now.astimezone(timezone.utc)
    first_start = now_utc.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    schedule = []
    for offset in range(count):
        starts_at = first_start + timedelta(hours=offset)
        ends_at = starts_at + timedelta(hours=1)
        key = starts_at.strftime("%Y%m%dT%H%MZ")
        schedule.append((demo_id(f"{key_prefix}-{key}"), starts_at, ends_at))
    return schedule


def future_movie_showtimes(
    now: datetime, count: int = 7, key_prefix: str = "showtime"
) -> list[tuple[uuid.UUID, datetime, datetime]]:
    """Return one stable synthetic evening showtime per upcoming UTC day."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if count < 1 or count > 14:
        raise ValueError("count must be between 1 and 14")
    now_utc = now.astimezone(timezone.utc)
    first_start = now_utc.replace(hour=13, minute=30, second=0, microsecond=0)
    if first_start <= now_utc:
        first_start += timedelta(days=1)
    schedule = []
    for offset in range(count):
        starts_at = first_start + timedelta(days=offset)
        ends_at = starts_at + timedelta(hours=2, minutes=4)
        key = starts_at.strftime("%Y%m%dT%H%MZ")
        schedule.append((demo_id(f"{key_prefix}-{key}"), starts_at, ends_at))
    return schedule


async def ensure(session, model, object_id, values):
    row = await session.get(model, object_id)
    if row is not None:
        return row
    row = model(id=object_id, **values)
    session.add(row)
    await session.flush()
    return row


async def seed(*, integration_test_database: bool = False) -> None:
    env_name = "LOCAL_DEMO_INTEGRATION_DATABASE_URL" if integration_test_database else "LOCAL_DEMO_DATABASE_URL"
    target_name = INTEGRATION_TEST_DB_NAME if integration_test_database else DEMO_DB_NAME
    raw_url = os.environ.get(env_name)
    if not raw_url:
        raise SystemExit(f"Set {env_name} explicitly; no fallback is permitted.")
    try:
        url = make_url(raw_url)
    except Exception:
        raise SystemExit(f"{env_name} is invalid.") from None
    if url.drivername != "postgresql+asyncpg" or url.database != target_name or url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit(f"Refusing seed: {env_name} must target loopback PostgreSQL {target_name}.")

    engine = create_async_engine(raw_url, pool_pre_ping=False, connect_args={"timeout": 5, "command_timeout": 20})
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    try:
        # Read-only preflight before any seed write. Require the exact allowlisted
        # database, expected migration head, and PostGIS extension.
        try:
            async with engine.connect() as connection:
                current_database = (await connection.execute(text("SELECT current_database()"))).scalar_one()
                server_address = (await connection.execute(text("SELECT inet_server_addr()::text"))).scalar_one_or_none()
                server_ip = ipaddress.ip_interface(server_address).ip if server_address else None
                revision_result = await connection.execute(text("SELECT version_num FROM alembic_version"))
                revisions = list(revision_result.scalars().all())
                postgis_version = (
                    await connection.execute(
                        text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")
                    )
                ).scalar_one_or_none()
                required_tables = (
                    "public.consumers",
                    "public.stores",
                    "public.flash_offers",
                    "public.capacity_windows",
                    "public.movies",
                    "public.cinemas",
                    "public.movie_showtimes",
                    "public.movie_seats",
                    "public.movie_seat_locks",
                )
                if (
                    current_database != target_name
                    or server_ip is None
                    or not server_ip.is_loopback
                    or len(revisions) != 1
                    or revisions[0] not in {"1c34a11c0001", "202612170001"}
                    or not postgis_version
                ):
                    raise SystemExit(
                        f"Refusing seed: expected {target_name} at migration 1c34a11c0001 with PostGIS."
                    )
                for table_name in required_tables:
                    exists = (
                        await connection.execute(
                            text("SELECT to_regclass(:table_name)"),
                            {"table_name": table_name},
                        )
                    ).scalar_one_or_none()
                    if exists is None:
                        raise SystemExit("Refusing seed: required demo schema is incomplete.")
        except SQLAlchemyError:
            raise SystemExit("Local demo database preflight failed; no seed rows were written.") from None

        async with session_factory() as session:
            async with session.begin():
                merchant = await ensure(session, Merchant, demo_id("merchant"), {
                    "legal_name": "KhaaliNahi Local Demo Kitchens", "brand_name": "Demo Local Group",
                    "vertical": "multi", "kyb_mode": "simulated", "kyb_status": "simulated_verified",
                    "status": "active",
                })
                dining_store = await ensure(session, Store, demo_id("restaurant"), {
                    "merchant_id": merchant.id, "store_code": "LOCAL-DEMO-REST-01",
                    "display_name": "Saffron Table (Demo)", "vertical": "restaurant",
                    "location": WKTElement("POINT(72.8777 19.0760)", srid=4326),
                    "city": "Mumbai", "address_line": "Synthetic demo location", "is_active": True,
                })
                cinema_store = await ensure(session, Store, demo_id("cinema-store"), {
                    "merchant_id": merchant.id, "store_code": "LOCAL-DEMO-CIN-01",
                    "display_name": "Screenhouse Demo", "vertical": "cinema",
                    "location": WKTElement("POINT(72.8777 19.0760)", srid=4326),
                    "city": "Mumbai", "address_line": "Synthetic demo location", "is_active": True,
                })
                offer = await ensure(session, FlashOffer, demo_id("dining-offer"), {
                    "store_id": dining_store.id, "title": "Early Table Set Menu",
                    "description": "Synthetic local demo offer. Not redeemable for real goods.",
                    "original_price": Decimal("800.00"), "offer_price": Decimal("560.00"),
                    "discount_percent": Decimal("30.00"), "quantity_available": 30,
                    "quantity_reserved": 0, "starts_at": now - timedelta(hours=1),
                    "expires_at": now + timedelta(days=3), "status": "active",
                })
                resource = await ensure(session, CapacityResource, demo_id("dining-resource"), {
                    "store_id": dining_store.id, "name": "Demo dining capacity",
                    "resource_type": "table", "unit": "guest", "is_active": True,
                })
                await ensure(session, CapacityWindow, demo_id("dining-window"), {
                    "resource_id": resource.id, "starts_at": now + timedelta(hours=1),
                    "ends_at": now + timedelta(hours=3), "total_capacity": 30,
                    "available_capacity": 30,
                })
                # Keep booking inventory available after the original fixed
                # demo window passes. These rows are deterministic and additive;
                # existing allocations and past windows are never rewritten.
                for window_id, starts_at, ends_at in future_dining_windows(now):
                    await ensure(session, CapacityWindow, window_id, {
                        "resource_id": resource.id, "starts_at": starts_at,
                        "ends_at": ends_at, "total_capacity": 30,
                        "available_capacity": 30,
                    })

                # A second independent synthetic restaurant/offer makes city
                # discovery meaningful while retaining additive, deterministic
                # seeding. It receives its own resource and namespaced windows.
                second_dining_store = await ensure(session, Store, demo_id("restaurant-02"), {
                    "merchant_id": merchant.id, "store_code": "LOCAL-DEMO-REST-02",
                    "display_name": "Cedar & Spice (Demo)", "vertical": "restaurant",
                    "location": WKTElement("POINT(72.8840 19.0800)", srid=4326),
                    "city": "Mumbai", "address_line": "Synthetic demo location 2", "is_active": True,
                })
                await ensure(session, FlashOffer, demo_id("dining-offer-02"), {
                    "store_id": second_dining_store.id, "title": "Cedar Lunch Thali (Demo)",
                    "description": "Synthetic local demo offer. Not redeemable for real goods.",
                    "original_price": Decimal("600.00"), "offer_price": Decimal("420.00"),
                    "discount_percent": Decimal("30.00"), "quantity_available": 24,
                    "quantity_reserved": 0, "starts_at": now - timedelta(hours=1),
                    "expires_at": now + timedelta(days=3), "status": "active",
                })
                second_resource = await ensure(session, CapacityResource, demo_id("dining-resource-02"), {
                    "store_id": second_dining_store.id, "name": "Demo dining capacity",
                    "resource_type": "table", "unit": "guest", "is_active": True,
                })
                for window_id, starts_at, ends_at in future_dining_windows(
                    now, key_prefix="dining-window-02"
                ):
                    await ensure(session, CapacityWindow, window_id, {
                        "resource_id": second_resource.id, "starts_at": starts_at,
                        "ends_at": ends_at, "total_capacity": 24,
                        "available_capacity": 24,
                    })
                cinema = await ensure(session, Cinema, demo_id("cinema"), {
                    "store_id": cinema_store.id, "name": "Screenhouse Demo",
                })
                movie = await ensure(session, Movie, demo_id("movie"), {
                    "title": "Monsoon Letters (Demo)", "synopsis": "A synthetic catalog entry for local testing.",
                    "language": "Hindi", "duration_minutes": 124, "rating": "U/A",
                    "genre": "Drama", "status": "active",
                })
                showtime = await ensure(session, MovieShowtime, demo_id("showtime"), {
                    "cinema_id": cinema.id, "movie_id": movie.id, "starts_at": now + timedelta(hours=5),
                    "ends_at": now + timedelta(hours=7, minutes=4), "base_price": Decimal("180.00"),
                    "status": "scheduled",
                })
                for row in range(1, 4):
                    for col in range(1, 5):
                        label = f"{chr(64 + row)}{col}"
                        await ensure(session, MovieSeat, demo_id(f"seat-{label}"), {
                            "showtime_id": showtime.id, "seat_label": label,
                            "seat_class": "standard", "price_surcharge": Decimal("0.00"),
                            "is_blocked": False,
                        })
                for showtime_id, starts_at, ends_at in future_movie_showtimes(now):
                    scheduled_show = await ensure(session, MovieShowtime, showtime_id, {
                        "cinema_id": cinema.id, "movie_id": movie.id,
                        "starts_at": starts_at, "ends_at": ends_at,
                        "base_price": Decimal("180.00"), "status": "scheduled",
                    })
                    for row in range(1, 4):
                        for col in range(1, 5):
                            label = f"{chr(64 + row)}{col}"
                            await ensure(session, MovieSeat, demo_id(f"seat-{showtime_id}-{label}"), {
                                "showtime_id": scheduled_show.id, "seat_label": label,
                                "seat_class": "standard", "price_surcharge": Decimal("0.00"),
                                "is_blocked": False,
                            })

                # Add a second synthetic cinema and movie with independently
                # namespaced future showtimes and mixed seat classes.
                second_cinema_store = await ensure(session, Store, demo_id("cinema-store-02"), {
                    "merchant_id": merchant.id, "store_code": "LOCAL-DEMO-CIN-02",
                    "display_name": "Moonlight Screens (Demo)", "vertical": "cinema",
                    "location": WKTElement("POINT(72.8890 19.0830)", srid=4326),
                    "city": "Mumbai", "address_line": "Synthetic demo cinema 2", "is_active": True,
                })
                second_cinema = await ensure(session, Cinema, demo_id("cinema-02"), {
                    "store_id": second_cinema_store.id, "name": "Moonlight Screens Demo",
                })
                second_movie = await ensure(session, Movie, demo_id("movie-02"), {
                    "title": "Paper Kites (Demo)", "synopsis": "A synthetic catalog entry for local testing.",
                    "language": "Hindi", "duration_minutes": 111, "rating": "U",
                    "genre": "Family", "status": "active",
                })
                second_schedule = future_movie_showtimes(now, key_prefix="showtime-02-daily")
                for showtime_id, starts_at, ends_at in second_schedule:
                    scheduled_show = await ensure(session, MovieShowtime, showtime_id, {
                        "cinema_id": second_cinema.id, "movie_id": second_movie.id,
                        "starts_at": starts_at, "ends_at": ends_at,
                        "base_price": Decimal("160.00"), "status": "scheduled",
                    })
                    for row in range(1, 4):
                        for col in range(1, 5):
                            label = f"{chr(64 + row)}{col}"
                            premium = row == 1
                            await ensure(session, MovieSeat, demo_id(f"seat-02-{showtime_id}-{label}"), {
                                "showtime_id": scheduled_show.id, "seat_label": label,
                                "seat_class": "premium" if premium else "standard",
                                "price_surcharge": Decimal("80.00") if premium else Decimal("0.00"),
                                "is_blocked": False,
                            })
                consumer = await ensure(session, Consumer, demo_id("consumer"), {
                    "pseudo_id": "synthetic-local-demo-customer",
                    "phone_hmac": hashlib.sha256(b"khaalinahi-local-demo-only").hexdigest(),
                    "phone_encrypted": None, "status": "active",
                })
            print("Synthetic local catalog is ready.")
            print(f"Configure CUSTOMER_DEMO_CONSUMER_ID={consumer.id} in the backend process environment.")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Explicitly insert missing synthetic rows.")
    parser.add_argument(
        "--integration-test-database", action="store_true",
        help="Select LOCAL_DEMO_INTEGRATION_DATABASE_URL and require perishable_yield_os_test.",
    )
    args = parser.parse_args()
    if not args.apply:
        raise SystemExit("No changes made. Review the script, then pass --apply to insert synthetic rows.")
    asyncio.run(seed(integration_test_database=args.integration_test_database))


if __name__ == "__main__":
    main()
