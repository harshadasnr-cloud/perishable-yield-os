"""Pure schema/metadata checks; no database connection is made."""

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import uuid

from app.database.base import Base
from app.models import MovieBooking, MovieSeatLock, Reservation
from app.schemas.marketplace import MovieBookingCreate, ReservationCreate
from app.api.v1.movies import list_movies, router as movies_router
import app.api.v1.movies as movies_api
from app.api.v1.marketplace import get_customer_reservation, list_customer_reservations
from app.schemas.marketplace import RedeemRequest
from fastapi import HTTPException
from pydantic import ValidationError
import pytest


def test_customer_reservation_contract_uses_authenticated_consumer() -> None:
    request = ReservationCreate(quantity=3, capacity_window_id="window-uuid")
    assert request.quantity == 3
    with pytest.raises(ValidationError):
        ReservationCreate(consumer_id="caller-controlled", capacity_window_id="window-uuid")


def test_movie_seat_selection_rejects_duplicates_and_overbooking() -> None:
    with pytest.raises(ValidationError):
        MovieBookingCreate(showtime_id="show", seat_ids=["a", "a"])
    with pytest.raises(ValidationError):
        MovieBookingCreate(showtime_id="show", seat_ids=[str(i) for i in range(11)])


def test_database_models_enforce_seat_and_idempotency_uniqueness() -> None:
    assert {"movies", "cinemas", "movie_showtimes", "movie_seats", "movie_bookings",
            "movie_booking_seats", "movie_seat_locks", "movie_payments", "movie_refunds"} <= set(Base.metadata.tables)
    lock_pk = [column.name for column in MovieSeatLock.__table__.primary_key.columns]
    assert lock_pk == ["seat_id"]
    assert any(index.unique and index.name == "uq_reservations_consumer_idempotency"
               for index in Reservation.__table__.indexes)
    assert any(constraint.name == "uq_movie_bookings_consumer_idem"
               for constraint in MovieBooking.__table__.constraints)


def test_added_database_identifiers_fit_postgresql_limit() -> None:
    for table in Base.metadata.tables.values():
        for constraint in table.constraints:
            if constraint.name:
                assert len(constraint.name) <= 63, constraint.name
        for index in table.indexes:
            assert len(index.name) <= 63, index.name


def test_static_movie_booking_history_route_precedes_movie_id_route() -> None:
    routes = [route for route in movies_router.routes if getattr(route, "path", None)]
    booking_history_index = next(i for i, route in enumerate(routes) if route.path == "/movies/bookings")
    dynamic_movie_index = next(i for i, route in enumerate(routes) if route.path == "/movies/{movie_id}")
    assert booking_history_index < dynamic_movie_index


@pytest.mark.asyncio
async def test_movie_qr_redemption_is_server_checked_and_single_use(monkeypatch) -> None:
    booking = SimpleNamespace(status="confirmed", booking_code="synthetic-random-code")
    showtime = SimpleNamespace()
    cinema = SimpleNamespace()
    store = SimpleNamespace(merchant_id=uuid.UUID(int=10))
    result = SimpleNamespace(one_or_none=lambda: (booking, showtime, cinema, store))
    db = SimpleNamespace(execute=AsyncMock(return_value=result), commit=AsyncMock())
    access_check = AsyncMock()
    monkeypatch.setattr(movies_api, "require_merchant_access", access_check)
    user = SimpleNamespace(id=uuid.UUID(int=11))

    response = await movies_api.redeem_movie_booking(
        RedeemRequest(reservation_code="synthetic-random-code"), user, db
    )

    assert response["status"] == "redeemed"
    assert booking.status == "redeemed"
    access_check.assert_awaited_once()
    db.commit.assert_awaited_once()

    with pytest.raises(HTTPException) as raised:
        await movies_api.redeem_movie_booking(
            RedeemRequest(reservation_code="synthetic-random-code"), user, db
        )
    assert raised.value.status_code == 409


def test_booking_migration_is_additive_and_follows_phase1b_head() -> None:
    migration = Path(__file__).parents[1] / "app/database/migrations/versions/1c34a11c0001_customer_dining_movies.py"
    source = migration.read_text(encoding="utf-8")
    assert 'revision: str = "1c34a11c0001"' in source
    assert 'down_revision: Union[str, Sequence[str], None] = "1b01c0ffee03"' in source
    assert "def upgrade()" in source and "def downgrade()" in source


@pytest.mark.asyncio
async def test_movie_discovery_reports_only_backend_derived_showtime_availability() -> None:
    movie = SimpleNamespace(
        id=uuid.UUID(int=1), title="Synthetic film", synopsis="Synthetic synopsis",
        language="Hindi", duration_minutes=100, rating="U", genre="Drama", poster_url=None,
    )
    result = SimpleNamespace(all=lambda: [(movie, 3, 160)])
    db = SimpleNamespace(execute=AsyncMock(return_value=result))

    response = await list_movies(db=db)

    assert response[0]["upcoming_showtime_count"] == 3
    assert response[0]["starting_price"] == "160"


@pytest.mark.asyncio
async def test_dining_booking_history_includes_actual_slot_and_total() -> None:
    starts_at = datetime(2027, 1, 3, 12, 30, tzinfo=timezone.utc)
    ends_at = datetime(2027, 1, 3, 13, 30, tzinfo=timezone.utc)
    reservation = SimpleNamespace(
        id=uuid.UUID(int=2), reservation_code="synthetic-booking-code", status="pending",
        quantity=2, created_at=starts_at,
    )
    offer = SimpleNamespace(title="Synthetic menu", offer_price=Decimal("420.00"))
    store = SimpleNamespace(display_name="Synthetic restaurant")
    window = SimpleNamespace(starts_at=starts_at, ends_at=ends_at)
    result = SimpleNamespace(all=lambda: [(reservation, offer, store, window)])
    db = SimpleNamespace(execute=AsyncMock(return_value=result))
    consumer = SimpleNamespace(id=uuid.UUID(int=3))

    rows = await list_customer_reservations(consumer=consumer, db=db)

    assert rows[0]["starts_at"] == starts_at.isoformat()
    assert rows[0]["ends_at"] == ends_at.isoformat()
    assert rows[0]["amount"] == "840.00"


@pytest.mark.asyncio
async def test_dining_booking_detail_keeps_null_slot_dates_for_legacy_rows() -> None:
    reservation = SimpleNamespace(
        id=uuid.UUID(int=4), reservation_code="synthetic-booking-code", status="pending",
        quantity=1, expires_at=datetime(2027, 1, 3, 12, 0, tzinfo=timezone.utc),
    )
    offer = SimpleNamespace(title="Synthetic menu", offer_price=Decimal("420.00"))
    store = SimpleNamespace(display_name="Synthetic restaurant")
    result = SimpleNamespace(one_or_none=lambda: (reservation, offer, store, None))
    db = SimpleNamespace(execute=AsyncMock(return_value=result))

    detail = await get_customer_reservation(
        reservation_id=reservation.id, consumer=SimpleNamespace(id=uuid.UUID(int=5)), db=db
    )

    assert detail["starts_at"] is None
    assert detail["ends_at"] is None
    assert detail["amount"] == "420.00"
