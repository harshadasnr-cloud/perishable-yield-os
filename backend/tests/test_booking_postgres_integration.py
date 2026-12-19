"""Opt-in PostgreSQL concurrency checks for an isolated local demo database.

These tests never run migrations and never use DATABASE_URL. They are skipped
unless LOCAL_DEMO_INTEGRATION_DATABASE_URL points at loopback
perishable_yield_os_test, whose schema and synthetic seed were prepared by the
operator. They never connect to or modify perishable_yield_os_demo.
"""

import asyncio
import ipaddress
import os
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import or_, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.v1.marketplace import (
    cancel_customer_reservation,
    list_customer_reservations,
    reserve_offer,
    simulate_payment,
)
from app.api.v1.movies import (
    cancel_movie_booking,
    create_movie_booking,
    get_movie_booking,
    list_movie_bookings,
    pay_movie_booking,
)
from app.models.capacity import CapacityWindow
from app.models.consumer import Consumer
from app.models.movie import MoviePayment, MovieRefund, MovieSeat, MovieSeatLock, MovieShowtime
from app.models.offer import FlashOffer
from app.schemas.marketplace import MovieBookingCreate, ReservationCreate

_NS = uuid.UUID("bc50f5f7-b2f0-40ca-8d83-909c24bf0936")
_TEST_DB = "perishable_yield_os_test"


async def _assert_test_database(connection) -> None:
    database, server_address = (
        await connection.execute(text("SELECT current_database(), inet_server_addr()::text"))
    ).one()
    assert database == _TEST_DB, "refusing integration test on unexpected database"
    assert server_address is not None and ipaddress.ip_address(server_address).is_loopback


def _id(name: str) -> uuid.UUID:
    return uuid.uuid5(_NS, f"khaalinahi-local-demo:{name}")


@pytest.fixture(scope="module")
def integration_url() -> str:
    raw = os.environ.get("LOCAL_DEMO_INTEGRATION_DATABASE_URL")
    if not raw:
        pytest.skip("Set LOCAL_DEMO_INTEGRATION_DATABASE_URL to opt in to isolated PostgreSQL tests.")
    try:
        parsed = make_url(raw)
    except Exception:
        pytest.fail("The isolated integration URL is invalid.")
    if parsed.drivername != "postgresql+asyncpg" or parsed.database != _TEST_DB or parsed.host not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("Refusing integration tests outside loopback perishable_yield_os_test.")
    return raw


@pytest.mark.asyncio
async def test_concurrent_dining_reservations_never_oversell(integration_url: str) -> None:
    engine = create_async_engine(integration_url, pool_pre_ping=False, connect_args={"timeout": 5, "command_timeout": 20})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    created: list[uuid.UUID] = []
    consumer = None
    try:
        async with engine.connect() as connection:
            await _assert_test_database(connection)
            assert (await connection.execute(text("SELECT to_regclass('public.movie_seat_locks')"))).scalar_one() is not None
        async with factory() as session:
            consumer = await session.get(Consumer, _id("consumer"))
            offer = await session.get(FlashOffer, _id("dining-offer"))
            window_result = await session.execute(
                select(CapacityWindow)
                .where(
                    CapacityWindow.resource_id == _id("dining-resource"),
                    CapacityWindow.starts_at > datetime.now(timezone.utc),
                    CapacityWindow.available_capacity > 0,
                )
                .order_by(CapacityWindow.starts_at)
                .limit(1)
            )
            window = window_result.scalar_one_or_none()
            assert consumer and offer and window
            window_id = window.id
            initial_available = min(window.available_capacity, offer.quantity_available - offer.quantity_reserved)

        async def attempt(index: int):
            async with factory() as session:
                try:
                    value = await reserve_offer(
                        _id("dining-offer"),
                        ReservationCreate(quantity=1, capacity_window_id=str(window_id)),
                        f"dining-concurrency-{uuid.uuid4().hex}-{index}", consumer, session,
                    )
                    return uuid.UUID(value["reservation_id"])
                except HTTPException as exc:
                    if exc.status_code == 409:
                        return None
                    raise

        outcomes = await asyncio.gather(*(attempt(i) for i in range(initial_available + 5)))
        created = [item for item in outcomes if item is not None]
        assert len(created) <= initial_available
        async with factory() as session:
            window = await session.get(CapacityWindow, window_id)
            assert window is not None and 0 <= window.available_capacity <= window.total_capacity
    finally:
        for reservation_id in created:
            async with factory() as session:
                seeded_consumer = await session.get(Consumer, _id("consumer"))
                if seeded_consumer is not None:
                    await cancel_customer_reservation(reservation_id, seeded_consumer, session)
        await engine.dispose()


@pytest.mark.asyncio
async def test_dining_idempotency_simulated_payment_history_and_cancellation(integration_url: str) -> None:
    engine = create_async_engine(integration_url, pool_pre_ping=False, connect_args={"timeout": 5, "command_timeout": 20})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    reservation_id: uuid.UUID | None = None
    consumer = None
    key = f"dining-idem-{uuid.uuid4().hex}"
    payment_key = f"dining-pay-{uuid.uuid4().hex}"
    try:
        async with engine.connect() as connection:
            await _assert_test_database(connection)
        async with factory() as session:
            consumer = await session.get(Consumer, _id("consumer"))
            offer = await session.get(FlashOffer, _id("dining-offer"))
            result = await session.execute(
                select(CapacityWindow)
                .where(
                    CapacityWindow.resource_id == _id("dining-resource"),
                    CapacityWindow.starts_at > datetime.now(timezone.utc),
                    CapacityWindow.available_capacity > 0,
                )
                .order_by(CapacityWindow.starts_at).limit(1)
            )
            window = result.scalar_one_or_none()
            assert consumer and offer and window
            window_id = window.id
        payload = ReservationCreate(quantity=1, capacity_window_id=str(window_id))
        async with factory() as session:
            first = await reserve_offer(_id("dining-offer"), payload, key, consumer, session)
            reservation_id = uuid.UUID(first["reservation_id"])
        async with factory() as session:
            retry = await reserve_offer(_id("dining-offer"), payload, key, consumer, session)
            assert retry["reservation_id"] == str(reservation_id)
        async with factory() as session:
            paid = await simulate_payment(reservation_id, payment_key, consumer, session)
        async with factory() as session:
            repeated = await simulate_payment(reservation_id, payment_key, consumer, session)
            assert repeated["payment_id"] == paid["payment_id"]
            assert repeated["reservation_status"] == "confirmed"
        async with factory() as session:
            with pytest.raises(HTTPException) as conflict:
                await simulate_payment(reservation_id, f"other-{uuid.uuid4().hex}", consumer, session)
            assert conflict.value.status_code == 409
        async with factory() as session:
            history = await list_customer_reservations(consumer, session)
            item = next(row for row in history if row["id"] == str(reservation_id))
            assert item["status"] == "confirmed" and item["starts_at"]
        async with factory() as session:
            canceled = await cancel_customer_reservation(reservation_id, consumer, session)
            assert canceled["status"] == "cancelled"
        async with factory() as session:
            history = await list_customer_reservations(consumer, session)
            item = next(row for row in history if row["id"] == str(reservation_id))
            assert item["status"] == "cancelled"
    finally:
        if reservation_id is not None and consumer is not None:
            async with factory() as session:
                try:
                    await cancel_customer_reservation(reservation_id, consumer, session)
                except HTTPException as exc:
                    if exc.status_code != 409:
                        raise
        await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_movie_seat_holds_have_one_winner(integration_url: str) -> None:
    engine = create_async_engine(integration_url, pool_pre_ping=False, connect_args={"timeout": 5, "command_timeout": 20})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    booking_id: uuid.UUID | None = None
    consumer = None
    try:
        async with engine.connect() as connection:
            await _assert_test_database(connection)
        async with factory() as session:
            consumer = await session.get(Consumer, _id("consumer"))
            showtime_result = await session.execute(
                select(MovieShowtime)
                .where(
                    MovieShowtime.movie_id == _id("movie"),
                    MovieShowtime.status == "scheduled",
                    MovieShowtime.starts_at > datetime.now(timezone.utc),
                )
                .order_by(MovieShowtime.starts_at)
                .limit(1)
            )
            showtime = showtime_result.scalar_one_or_none()
            assert consumer and showtime
            now = datetime.now(timezone.utc)
            seat_result = await session.execute(
                select(MovieSeat)
                .outerjoin(MovieSeatLock, MovieSeatLock.seat_id == MovieSeat.id)
                .where(
                    MovieSeat.showtime_id == showtime.id,
                    MovieSeat.is_blocked.is_(False),
                    or_(
                        MovieSeatLock.seat_id.is_(None),
                        MovieSeatLock.expires_at.is_not(None) & (MovieSeatLock.expires_at <= now),
                    ),
                )
                .order_by(MovieSeat.seat_label)
                .limit(1)
            )
            seat = seat_result.scalar_one_or_none()
            assert consumer and showtime and seat
            showtime_id = showtime.id
            seat_id = seat.id

        async def attempt(key: str):
            async with factory() as session:
                try:
                    return await create_movie_booking(
                        MovieBookingCreate(showtime_id=str(showtime_id), seat_ids=[str(seat_id)]),
                        key, consumer, session,
                    )
                except HTTPException as exc:
                    if exc.status_code == 409:
                        return None
                    raise

        outcomes = await asyncio.gather(
            attempt(f"movie-seat-{uuid.uuid4().hex}"), attempt(f"movie-seat-{uuid.uuid4().hex}")
        )
        winners = [item for item in outcomes if item is not None]
        assert len(winners) == 1
        booking_id = uuid.UUID(winners[0]["booking_id"])
    finally:
        if booking_id is not None:
            from app.api.v1.movies import cancel_movie_booking
            async with factory() as session:
                seeded_consumer = await session.get(Consumer, _id("consumer"))
                if seeded_consumer is not None:
                    await cancel_movie_booking(booking_id, seeded_consumer, session)
        await engine.dispose()


@pytest.mark.asyncio
async def test_movie_hold_simulated_checkout_and_confirmation(integration_url: str) -> None:
    """Exercise the API path used by showtime selection through ticket confirmation."""
    engine = create_async_engine(integration_url, pool_pre_ping=False, connect_args={"timeout": 5, "command_timeout": 20})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    booking_id: uuid.UUID | None = None
    consumer = None
    payment_key = f"movie-demo-pay-{uuid.uuid4().hex}"
    booking_key = f"movie-demo-book-{uuid.uuid4().hex}"
    try:
        async with engine.connect() as connection:
            await _assert_test_database(connection)
        async with factory() as session:
            consumer = await session.get(Consumer, _id("consumer"))
            showtime_result = await session.execute(
                select(MovieShowtime)
                .where(
                    MovieShowtime.movie_id == _id("movie"),
                    MovieShowtime.status == "scheduled",
                    MovieShowtime.starts_at > datetime.now(timezone.utc),
                )
                .order_by(MovieShowtime.starts_at)
                .limit(1)
            )
            showtime = showtime_result.scalar_one_or_none()
            assert consumer and showtime
            now = datetime.now(timezone.utc)
            seat_result = await session.execute(
                select(MovieSeat)
                .outerjoin(MovieSeatLock, MovieSeatLock.seat_id == MovieSeat.id)
                .where(
                    MovieSeat.showtime_id == showtime.id,
                    MovieSeat.is_blocked.is_(False),
                    or_(
                        MovieSeatLock.seat_id.is_(None),
                        MovieSeatLock.expires_at.is_not(None) & (MovieSeatLock.expires_at <= now),
                    ),
                )
                .order_by(MovieSeat.seat_label)
                .limit(1)
            )
            seat = seat_result.scalar_one_or_none()
            assert seat
            showtime_id, seat_id = showtime.id, seat.id

        async with factory() as session:
            payload = MovieBookingCreate(showtime_id=str(showtime_id), seat_ids=[str(seat_id)])
            created = await create_movie_booking(payload, booking_key, consumer, session)
            booking_id = uuid.UUID(created["booking_id"])
            assert created["status"] == "pending"
            assert created["simulated_payment_only"] is True

        async with factory() as session:
            retry = await create_movie_booking(
                MovieBookingCreate(showtime_id=str(showtime_id), seat_ids=[str(seat_id)]),
                booking_key, consumer, session,
            )
            assert retry["booking_id"] == str(booking_id)

        async with factory() as session:
            payment = await pay_movie_booking(booking_id, payment_key, consumer, session)
            assert payment["booking_status"] == "confirmed"
            assert payment["simulated"] is True
        async with factory() as session:
            repeated_payment = await pay_movie_booking(booking_id, payment_key, consumer, session)
            assert repeated_payment["payment_id"] == payment["payment_id"]
            with pytest.raises(HTTPException) as conflict:
                await pay_movie_booking(booking_id, f"other-{uuid.uuid4().hex}", consumer, session)
            assert conflict.value.status_code == 409
            detail = await get_movie_booking(booking_id, consumer, session)
            assert detail["status"] == "confirmed"
            assert detail["seats"]
            assert detail["qr_payload"] == payment["qr_payload"]
            assert detail["simulated_payment_only"] is True
            history = await list_movie_bookings(consumer, session)
            assert any(row["id"] == str(booking_id) and row["status"] == "confirmed" for row in history)
        async with factory() as session:
            canceled = await cancel_movie_booking(booking_id, consumer, session)
            assert canceled["status"] == "cancelled"
        async with factory() as session:
            detail = await get_movie_booking(booking_id, consumer, session)
            assert detail["status"] == "cancelled"
            payment_row = await session.get(MoviePayment, uuid.UUID(payment["payment_id"]))
            assert payment_row is not None and payment_row.status == "refunded"
            refund_result = await session.execute(select(MovieRefund).where(MovieRefund.payment_id == payment_row.id))
            refund = refund_result.scalar_one()
            assert refund.status == "success"
            history = await list_movie_bookings(consumer, session)
            assert any(row["id"] == str(booking_id) and row["status"] == "cancelled" for row in history)
    finally:
        if booking_id is not None:
            async with factory() as session:
                seeded_consumer = await session.get(Consumer, _id("consumer"))
                if seeded_consumer is not None:
                    try:
                        await cancel_movie_booking(booking_id, seeded_consumer, session)
                    except HTTPException as exc:
                        if exc.status_code != 409:
                            raise
        await engine.dispose()
