"""Customer movie discovery and transaction-safe seat booking APIs."""

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from geoalchemy2 import Geography
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.customer_auth import get_current_customer
from app.api.dependencies import get_db_session
from app.api.rbac import require_merchant_access
from app.api.v1.auth import get_current_user
from app.models.consumer import Consumer
from app.models.identity import Store, User
from app.models.movie import (
    Cinema,
    Movie,
    MovieBooking,
    MovieBookingSeat,
    MoviePayment,
    MovieRefund,
    MovieSeat,
    MovieSeatLock,
    MovieShowtime,
)
from app.schemas.marketplace import MovieBookingCreate, RedeemRequest

router = APIRouter(prefix="/movies", tags=["Movies"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.get("")
async def list_movies(q: str | None = None, language: str | None = None, city: str | None = None, db: AsyncSession = Depends(get_db_session)):
    now = _now()
    availability = (
        select(
            MovieShowtime.movie_id.label("movie_id"),
            func.count(MovieShowtime.id).label("showtime_count"),
            func.min(MovieShowtime.base_price).label("starting_price"),
        )
        .join(Cinema, Cinema.id == MovieShowtime.cinema_id)
        .join(Store, Store.id == Cinema.store_id)
        .where(
            MovieShowtime.status == "scheduled",
            MovieShowtime.starts_at > now,
            Store.is_active.is_(True),
        )
    )
    if city:
        availability = availability.where(Store.city.ilike(city.strip()))
    availability = availability.group_by(MovieShowtime.movie_id).subquery()
    statement = (
        select(Movie, availability.c.showtime_count, availability.c.starting_price)
        .outerjoin(availability, availability.c.movie_id == Movie.id)
        .where(Movie.status == "active")
    )
    if q:
        statement = statement.where(Movie.title.ilike(f"%{q.strip()}%"))
    if language:
        statement = statement.where(Movie.language.ilike(language.strip()))
    if city:
        statement = statement.where(availability.c.showtime_count.is_not(None))
    result = await db.execute(statement.order_by(Movie.title).limit(100))
    return [
        {
            "id": str(movie.id), "title": movie.title, "synopsis": movie.synopsis,
            "language": movie.language, "duration_minutes": movie.duration_minutes,
            "rating": movie.rating, "genre": movie.genre, "poster_url": movie.poster_url,
            "upcoming_showtime_count": int(showtime_count or 0),
            "starting_price": str(starting_price) if starting_price is not None else None,
        }
        for movie, showtime_count, starting_price in result.all()
    ]


@router.get("/cinemas")
async def list_cinemas(
    q: str | None = None, city: str | None = None,
    latitude: float | None = None, longitude: float | None = None,
    radius_meters: int = 25000, db: AsyncSession = Depends(get_db_session),
):
    statement = select(Cinema, Store).join(Store, Store.id == Cinema.store_id).where(Store.is_active.is_(True))
    if q:
        statement = statement.where(Cinema.name.ilike(f"%{q.strip()}%"))
    if city:
        statement = statement.where(Store.city.ilike(city.strip()))
    if latitude is not None and longitude is not None:
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise HTTPException(status_code=422, detail="Invalid location coordinates.")
        point = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326).cast(
            Geography(geometry_type="POINT", srid=4326)
        )
        statement = statement.where(func.ST_DWithin(Store.location, point, min(max(radius_meters, 100), 100000)))
        statement = statement.order_by(func.ST_Distance(Store.location, point))
    else:
        statement = statement.order_by(Store.city, Cinema.name)
    result = await db.execute(statement.limit(100))
    return [{"id": str(cinema.id), "name": cinema.name, "city": store.city,
             "address": store.address_line} for cinema, store in result.all()]


@router.get("/bookings")
async def list_movie_bookings(consumer: Consumer = Depends(get_current_customer), db: AsyncSession = Depends(get_db_session)):
    result = await db.execute(
        select(MovieBooking, MovieShowtime, Movie, Cinema)
        .join(MovieShowtime, MovieShowtime.id == MovieBooking.showtime_id)
        .join(Movie, Movie.id == MovieShowtime.movie_id)
        .join(Cinema, Cinema.id == MovieShowtime.cinema_id)
        .where(MovieBooking.consumer_id == consumer.id)
        .order_by(MovieBooking.created_at.desc()).limit(100)
    )
    return [{"id": str(booking.id), "code": booking.booking_code, "status": booking.status,
             "movie_title": movie.title, "cinema_name": cinema.name,
             "starts_at": show.starts_at.isoformat(), "amount": str(booking.total_amount),
             "qr_payload": booking.booking_code}
            for booking, show, movie, cinema in result.all()]


@router.get("/{movie_id}")
async def get_movie(movie_id: uuid.UUID, city: str | None = None, db: AsyncSession = Depends(get_db_session)):
    movie = await db.get(Movie, movie_id)
    if movie is None or movie.status != "active":
        raise HTTPException(status_code=404, detail="Movie not found.")
    showtime_statement = (
        select(MovieShowtime, Cinema, Store)
        .join(Cinema, Cinema.id == MovieShowtime.cinema_id)
        .join(Store, Store.id == Cinema.store_id)
        .where(MovieShowtime.movie_id == movie.id, MovieShowtime.status == "scheduled",
               MovieShowtime.starts_at > _now(), Store.is_active.is_(True))
        .order_by(MovieShowtime.starts_at).limit(100)
    )
    if city:
        showtime_statement = showtime_statement.where(Store.city.ilike(city.strip()))
    result = await db.execute(showtime_statement)
    return {"id": str(movie.id), "title": movie.title, "synopsis": movie.synopsis,
            "language": movie.language, "duration_minutes": movie.duration_minutes,
            "rating": movie.rating, "genre": movie.genre, "poster_url": movie.poster_url,
            "showtimes": [{"id": str(show.id), "cinema_id": str(cinema.id),
                           "cinema_name": cinema.name, "city": store.city,
                           "starts_at": show.starts_at.isoformat(), "ends_at": show.ends_at.isoformat(),
                           "base_price": str(show.base_price)}
                          for show, cinema, store in result.all()]}


@router.get("/showtimes/{showtime_id}/seats")
async def list_showtime_seats(showtime_id: uuid.UUID, db: AsyncSession = Depends(get_db_session)):
    showtime = await db.get(MovieShowtime, showtime_id)
    if showtime is None or showtime.status != "scheduled" or showtime.starts_at <= _now():
        raise HTTPException(status_code=404, detail="Showtime not found.")
    result = await db.execute(
        select(MovieSeat, MovieSeatLock)
        .outerjoin(MovieSeatLock, MovieSeatLock.seat_id == MovieSeat.id)
        .where(MovieSeat.showtime_id == showtime.id)
        .order_by(MovieSeat.seat_label)
    )
    now = _now()
    return [{"id": str(seat.id), "label": seat.seat_label, "class": seat.seat_class,
             "price": str(showtime.base_price + seat.price_surcharge),
             "available": (not seat.is_blocked and (lock is None or
                 (lock.expires_at is not None and lock.expires_at <= now)))}
            for seat, lock in result.all()]


@router.post("/bookings", status_code=201)
async def create_movie_booking(
    data: MovieBookingCreate,
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    try:
        showtime_id = uuid.UUID(data.showtime_id)
        requested_ids = sorted({uuid.UUID(value) for value in data.seat_ids}, key=str)
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Invalid showtime or seat selection.") from None
    if len(requested_ids) != len(data.seat_ids):
        raise HTTPException(status_code=422, detail="Seat selections must be unique.")

    show_result = await db.execute(select(MovieShowtime).where(MovieShowtime.id == showtime_id).with_for_update())
    showtime = show_result.scalar_one_or_none()
    if showtime is None or showtime.status != "scheduled" or showtime.starts_at <= _now():
        raise HTTPException(status_code=409, detail="Showtime is unavailable.")

    duplicate_result = await db.execute(select(MovieBooking).where(
        MovieBooking.consumer_id == consumer.id, MovieBooking.idempotency_key == idempotency_key
    ).with_for_update())
    duplicate = duplicate_result.scalar_one_or_none()
    if duplicate is not None:
        selected = await db.execute(select(MovieBookingSeat.seat_id).where(MovieBookingSeat.booking_id == duplicate.id))
        old_seats = sorted((row[0] for row in selected.all()), key=str)
        if duplicate.showtime_id != showtime.id or old_seats != requested_ids:
            raise HTTPException(status_code=409, detail="Idempotency key was already used for a different booking.")
        await db.commit()
        return {"booking_id": str(duplicate.id), "booking_code": duplicate.booking_code,
                "status": duplicate.status, "amount_due": str(duplicate.total_amount),
                "qr_payload": duplicate.booking_code, "simulated_payment_only": True}

    seat_result = await db.execute(
        select(MovieSeat).where(MovieSeat.showtime_id == showtime.id,
                                MovieSeat.id.in_(requested_ids), MovieSeat.is_blocked.is_(False))
        .order_by(MovieSeat.id).with_for_update()
    )
    seats = seat_result.scalars().all()
    if len(seats) != len(requested_ids):
        raise HTTPException(status_code=409, detail="One or more selected seats are unavailable.")

    # The showtime and seat rows are locked in deterministic order. Expired
    # lease rows are deleted before the unique seat locks are inserted.
    await db.execute(delete(MovieSeatLock).where(
        MovieSeatLock.seat_id.in_(requested_ids), MovieSeatLock.expires_at.is_not(None),
        MovieSeatLock.expires_at <= _now(),
    ))
    active_locks = await db.execute(select(MovieSeatLock.seat_id).where(MovieSeatLock.seat_id.in_(requested_ids)))
    if active_locks.first() is not None:
        raise HTTPException(status_code=409, detail="One or more selected seats have been taken.")

    total = sum((showtime.base_price + seat.price_surcharge for seat in seats), start=showtime.base_price * 0)
    expires_at = min(showtime.starts_at, _now() + timedelta(minutes=10))
    booking = MovieBooking(
        consumer_id=consumer.id, showtime_id=showtime.id,
        booking_code=secrets.token_urlsafe(18), idempotency_key=idempotency_key,
        status="pending", total_amount=total, expires_at=expires_at,
    )
    db.add(booking)
    await db.flush()
    for seat in seats:
        db.add(MovieBookingSeat(booking_id=booking.id, seat_id=seat.id,
                               seat_label_snapshot=seat.seat_label,
                               unit_price=showtime.base_price + seat.price_surcharge))
        db.add(MovieSeatLock(seat_id=seat.id, booking_id=booking.id, expires_at=expires_at))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Booking request conflicted with another attempt.") from None
    return {"booking_id": str(booking.id), "booking_code": booking.booking_code,
            "status": booking.status, "amount_due": str(booking.total_amount),
            "expires_at": booking.expires_at.isoformat(), "qr_payload": booking.booking_code,
            "simulated_payment_only": True}


@router.post("/bookings/{booking_id}/pay")
async def pay_movie_booking(
    booking_id: uuid.UUID,
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
    consumer: Consumer = Depends(get_current_customer),
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(select(MovieBooking).where(MovieBooking.id == booking_id).with_for_update())
    booking = result.scalar_one_or_none()
    if booking is None or booking.consumer_id != consumer.id:
        raise HTTPException(status_code=404, detail="Booking not found.")
    prior_result = await db.execute(select(MoviePayment).where(MoviePayment.booking_id == booking.id).with_for_update())
    prior = prior_result.scalar_one_or_none()
    if prior is not None:
        if prior.idempotency_key != idempotency_key:
            raise HTTPException(status_code=409, detail="Booking payment was already processed.")
        return {"payment_id": str(prior.id), "status": prior.status,
                "booking_status": booking.status, "booking_code": booking.booking_code,
                "qr_payload": booking.booking_code, "simulated": True}
    if booking.status != "pending":
        raise HTTPException(status_code=409, detail="Booking is not awaiting payment.")
    if booking.expires_at <= _now():
        booking.status = "expired"
        await db.execute(delete(MovieSeatLock).where(MovieSeatLock.booking_id == booking.id))
        await db.commit()
        raise HTTPException(status_code=410, detail="Booking hold has expired.")
    reused = await db.execute(select(MoviePayment.id).where(MoviePayment.idempotency_key == idempotency_key))
    if reused.first() is not None:
        raise HTTPException(status_code=409, detail="Payment idempotency key was already used.")
    payment = MoviePayment(
        booking_id=booking.id, idempotency_key=idempotency_key, amount=booking.total_amount,
        currency="INR", provider="mock", provider_reference=f"MOCK-{secrets.token_hex(12).upper()}",
        status="success", is_simulated=True,
    )
    booking.status = "confirmed"
    await db.execute(update(MovieSeatLock).where(MovieSeatLock.booking_id == booking.id)
                     .values(expires_at=None, confirmed_at=_now()))
    db.add(payment)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Payment request conflicted with another attempt.") from None
    return {"payment_id": str(payment.id), "status": "success", "booking_status": "confirmed",
            "booking_code": booking.booking_code, "qr_payload": booking.booking_code,
            "simulated": True}


@router.get("/bookings/{booking_id}")
async def get_movie_booking(booking_id: uuid.UUID, consumer: Consumer = Depends(get_current_customer), db: AsyncSession = Depends(get_db_session)):
    result = await db.execute(
        select(MovieBooking, MovieShowtime, Movie, Cinema)
        .join(MovieShowtime, MovieShowtime.id == MovieBooking.showtime_id)
        .join(Movie, Movie.id == MovieShowtime.movie_id)
        .join(Cinema, Cinema.id == MovieShowtime.cinema_id)
        .where(MovieBooking.id == booking_id, MovieBooking.consumer_id == consumer.id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Booking not found.")
    booking, show, movie, cinema = row
    seats_result = await db.execute(select(MovieBookingSeat.seat_label_snapshot)
                                    .where(MovieBookingSeat.booking_id == booking.id)
                                    .order_by(MovieBookingSeat.seat_label_snapshot))
    return {"id": str(booking.id), "code": booking.booking_code, "status": booking.status,
            "movie_title": movie.title, "cinema_name": cinema.name,
            "starts_at": show.starts_at.isoformat(), "ends_at": show.ends_at.isoformat(),
            "seats": [row[0] for row in seats_result.all()], "amount": str(booking.total_amount),
            "expires_at": booking.expires_at.isoformat(), "qr_payload": booking.booking_code,
            "simulated_payment_only": True}


@router.post("/bookings/{booking_id}/cancel")
async def cancel_movie_booking(booking_id: uuid.UUID, consumer: Consumer = Depends(get_current_customer), db: AsyncSession = Depends(get_db_session)):
    result = await db.execute(select(MovieBooking).where(MovieBooking.id == booking_id).with_for_update())
    booking = result.scalar_one_or_none()
    if booking is None or booking.consumer_id != consumer.id:
        raise HTTPException(status_code=404, detail="Booking not found.")
    show = await db.get(MovieShowtime, booking.showtime_id)
    if booking.status not in {"pending", "confirmed"} or (show is not None and show.starts_at <= _now()):
        raise HTTPException(status_code=409, detail="This booking can no longer be canceled.")
    payment_result = await db.execute(select(MoviePayment).where(MoviePayment.booking_id == booking.id).with_for_update())
    payment = payment_result.scalar_one_or_none()
    if payment is not None and payment.status == "success":
        payment.status = "refunded"
        db.add(MovieRefund(payment_id=payment.id, amount=payment.amount,
                           reason="Customer cancellation", provider_reference=f"MOCK-REFUND-{secrets.token_hex(10).upper()}",
                           status="success"))
    booking.status = "cancelled"
    await db.execute(delete(MovieSeatLock).where(MovieSeatLock.booking_id == booking.id))
    await db.commit()
    return {"id": str(booking.id), "status": "cancelled", "refund_mode": "simulated_if_paid"}


@router.post("/bookings/redeem")
async def redeem_movie_booking(data: RedeemRequest, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db_session)):
    result = await db.execute(
        select(MovieBooking, MovieShowtime, Cinema, Store)
        .join(MovieShowtime, MovieShowtime.id == MovieBooking.showtime_id)
        .join(Cinema, Cinema.id == MovieShowtime.cinema_id)
        .join(Store, Store.id == Cinema.store_id)
        .where(MovieBooking.booking_code == data.reservation_code)
        .with_for_update(of=MovieBooking)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Ticket not found.")
    booking, _, cinema, store = row
    await require_merchant_access(store.merchant_id, {"owner", "manager", "staff"}, user, db)
    if booking.status != "confirmed":
        raise HTTPException(status_code=409, detail="Ticket is not valid or has already been used.")
    booking.status = "redeemed"
    await db.commit()
    return {"booking_code": booking.booking_code, "status": "redeemed"}
