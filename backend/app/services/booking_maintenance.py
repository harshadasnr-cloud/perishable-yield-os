"""Bounded expiry work for pending Dining and Movies holds."""

from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.capacity import CapacityAllocation, CapacityWindow
from app.models.movie import MovieBooking, MovieSeatLock
from app.models.offer import FlashOffer
from app.models.reservation import Reservation


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def release_dining_inventory(session: AsyncSession, reservation: Reservation) -> None:
    """Release one Dining hold once, locking offer then slot then allocation."""
    probe = await session.execute(
        select(CapacityAllocation).where(CapacityAllocation.reservation_id == reservation.id)
    )
    allocation_hint = probe.scalar_one_or_none()
    if allocation_hint is None:
        return

    offer_result = await session.execute(
        select(FlashOffer).where(FlashOffer.id == reservation.offer_id).with_for_update()
    )
    offer = offer_result.scalar_one_or_none()
    window_result = await session.execute(
        select(CapacityWindow).where(CapacityWindow.id == allocation_hint.window_id).with_for_update()
    )
    window = window_result.scalar_one_or_none()
    allocation_result = await session.execute(
        select(CapacityAllocation)
        .where(CapacityAllocation.reservation_id == reservation.id)
        .with_for_update()
    )
    allocation = allocation_result.scalar_one_or_none()
    if allocation is None or allocation.status in {"released", "redeemed"}:
        return
    if window is not None:
        window.available_capacity = min(window.total_capacity, window.available_capacity + allocation.quantity)
    if offer is not None:
        offer.quantity_reserved = max(0, offer.quantity_reserved - reservation.quantity)
        if offer.status == "sold_out" and offer.expires_at > _now():
            offer.status = "active"
    allocation.status = "released"


async def expire_due_bookings(session: AsyncSession, *, batch_size: int = 100) -> tuple[int, int]:
    """Expire at most one indexed batch; caller owns the transaction and commit."""
    if batch_size < 1 or batch_size > 1000:
        raise ValueError("batch_size must be between 1 and 1000")
    now = _now()
    dining_result = await session.execute(
        select(Reservation)
        .where(Reservation.status == "pending", Reservation.expires_at <= now)
        .order_by(Reservation.expires_at, Reservation.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    dining_rows = dining_result.scalars().all()
    for reservation in dining_rows:
        reservation.status = "expired"
        await release_dining_inventory(session, reservation)

    movie_result = await session.execute(
        select(MovieBooking)
        .where(MovieBooking.status == "pending", MovieBooking.expires_at <= now)
        .order_by(MovieBooking.expires_at, MovieBooking.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    movie_rows = movie_result.scalars().all()
    for booking in movie_rows:
        booking.status = "expired"
        await session.execute(delete(MovieSeatLock).where(MovieSeatLock.booking_id == booking.id))
    return len(dining_rows), len(movie_rows)
