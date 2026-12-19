"""Pure tests for additive local-demo availability and its API response mapping."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import uuid

import pytest

from app.api.v1.marketplace import list_offer_slots
from scripts.seed_local_demo import future_dining_windows, future_movie_showtimes


def test_dining_seed_schedule_is_future_stable_and_capacity_window_shaped() -> None:
    now = datetime(2026, 12, 2, 10, 37, 18, tzinfo=timezone.utc)
    schedule = future_dining_windows(now)

    assert len(schedule) == 8
    assert schedule == future_dining_windows(now + timedelta(minutes=20))
    assert len({window_id for window_id, _, _ in schedule}) == len(schedule)
    assert all(starts_at > now and ends_at > starts_at for _, starts_at, ends_at in schedule)
    assert all((ends_at - starts_at) == timedelta(hours=1) for _, starts_at, ends_at in schedule)
    assert all(schedule[index + 1][1] - row[1] == timedelta(hours=1)
               for index, row in enumerate(schedule[:-1]))


def test_movie_seed_schedule_keeps_future_showtimes_and_stable_daily_ids() -> None:
    now = datetime(2026, 12, 2, 10, 37, tzinfo=timezone.utc)
    schedule = future_movie_showtimes(now)

    assert len(schedule) == 7
    assert schedule == future_movie_showtimes(now + timedelta(minutes=20))
    assert len({showtime_id for showtime_id, _, _ in schedule}) == len(schedule)
    assert all(starts_at > now and ends_at > starts_at for _, starts_at, ends_at in schedule)
    assert all(starts_at.hour == 13 and starts_at.minute == 30 for _, starts_at, _ in schedule)
    assert all(schedule[index + 1][1] - row[1] == timedelta(days=1)
               for index, row in enumerate(schedule[:-1]))


def test_each_synthetic_venue_gets_distinct_schedule_ids() -> None:
    now = datetime(2026, 12, 2, 10, 37, tzinfo=timezone.utc)
    dining_a = {row[0] for row in future_dining_windows(now, key_prefix="dining-a")}
    dining_b = {row[0] for row in future_dining_windows(now, key_prefix="dining-b")}
    movie_a = {row[0] for row in future_movie_showtimes(now, key_prefix="cinema-a")}
    movie_b = {row[0] for row in future_movie_showtimes(now, key_prefix="cinema-b")}
    assert dining_a.isdisjoint(dining_b)
    assert movie_a.isdisjoint(movie_b)


@pytest.mark.parametrize("schedule", [future_dining_windows, future_movie_showtimes])
def test_demo_schedule_rejects_naive_clock(schedule) -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        schedule(datetime(2026, 12, 2, 10, 0))


@pytest.mark.asyncio
async def test_offer_slots_api_maps_real_capacity_rows_without_fabrication() -> None:
    offer_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    starts_at = now + timedelta(hours=1)
    window = SimpleNamespace(
        id=uuid.uuid4(), starts_at=starts_at, ends_at=starts_at + timedelta(hours=1),
        available_capacity=30,
    )
    resource = SimpleNamespace(name="Demo dining capacity")
    db = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(
            id=offer_id, status="active", starts_at=now - timedelta(hours=1),
            expires_at=now + timedelta(days=3), quantity_available=30, quantity_reserved=0,
            store_id=uuid.uuid4(),
        )),
        execute=AsyncMock(return_value=SimpleNamespace(all=Mock(return_value=[(window, resource)]))),
    )

    response = await list_offer_slots(offer_id, db)

    assert response == [{
        "id": str(window.id), "resource": resource.name,
        "starts_at": starts_at.isoformat(),
        "ends_at": window.ends_at.isoformat(), "available_capacity": 30,
    }]
    db.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_offer_slots_api_returns_empty_for_expired_offer_without_querying_slots() -> None:
    now = datetime.now(timezone.utc)
    db = SimpleNamespace(
        get=AsyncMock(return_value=SimpleNamespace(
            status="active", starts_at=now - timedelta(days=4),
            expires_at=now - timedelta(seconds=1), quantity_available=30,
            quantity_reserved=0,
        )),
        execute=AsyncMock(),
    )

    assert await list_offer_slots(uuid.uuid4(), db) == []
    db.execute.assert_not_awaited()
