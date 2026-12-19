"""Cinema catalog, showtimes, seat inventory and customer movie bookings."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.schema import conv

from app.database.base import Base


class Movie(Base):
    __tablename__ = "movies"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    title: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    synopsis: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(40), nullable=False, default="Hindi")
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[str | None] = mapped_column(String(16))
    genre: Mapped[str | None] = mapped_column(String(100))
    poster_url: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default=text("'active'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("duration_minutes > 0", name=conv("ck_movies_duration_positive")),
        CheckConstraint("status IN ('active','inactive')", name=conv("ck_movies_valid_status")),
    )


class Cinema(Base):
    """A cinema is a merchant-owned Store with movie-specific presentation."""

    __tablename__ = "cinemas"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    store_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class MovieShowtime(Base):
    __tablename__ = "movie_showtimes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    cinema_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cinemas.id", ondelete="CASCADE"), nullable=False)
    movie_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movies.id", ondelete="RESTRICT"), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    base_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="scheduled", server_default=text("'scheduled'"))

    cinema: Mapped[Cinema] = relationship()
    movie: Mapped[Movie] = relationship()
    seats: Mapped[list["MovieSeat"]] = relationship(back_populates="showtime", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name=conv("ck_movie_showtimes_valid_period")),
        CheckConstraint("base_price > 0", name=conv("ck_movie_showtimes_positive_price")),
        CheckConstraint("status IN ('scheduled','cancelled','completed')", name=conv("ck_movie_showtimes_valid_status")),
        Index("ix_movie_showtimes_cinema_starts", "cinema_id", "starts_at"),
    )


class MovieSeat(Base):
    __tablename__ = "movie_seats"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    showtime_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_showtimes.id", ondelete="CASCADE"), nullable=False)
    seat_label: Mapped[str] = mapped_column(String(16), nullable=False)
    seat_class: Mapped[str] = mapped_column(String(24), nullable=False, default="standard")
    price_surcharge: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0"))
    is_blocked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    showtime: Mapped[MovieShowtime] = relationship(back_populates="seats")

    __table_args__ = (
        UniqueConstraint("showtime_id", "seat_label", name=conv("uq_movie_seats_showtime_label")),
        CheckConstraint("price_surcharge >= 0", name=conv("ck_movie_seats_nonnegative_surcharge")),
    )


class MovieBooking(Base):
    __tablename__ = "movie_bookings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    consumer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("consumers.id", ondelete="RESTRICT"), nullable=False)
    showtime_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_showtimes.id", ondelete="RESTRICT"), nullable=False)
    booking_code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default=text("'pending'"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    seats: Mapped[list["MovieBookingSeat"]] = relationship(back_populates="booking", cascade="all, delete-orphan")
    payment: Mapped["MoviePayment | None"] = relationship(back_populates="booking", uselist=False)

    __table_args__ = (
        UniqueConstraint("consumer_id", "idempotency_key", name=conv("uq_movie_bookings_consumer_idem")),
        CheckConstraint("total_amount > 0", name=conv("ck_movie_bookings_positive_amount")),
        CheckConstraint("status IN ('pending','confirmed','cancelled','expired','redeemed')", name=conv("ck_movie_bookings_valid_status")),
        Index("ix_movie_bookings_consumer_created", "consumer_id", "created_at"),
        Index(
            "ix_movie_bookings_pending_expiry", "expires_at", "id",
            postgresql_where=text("status = 'pending'"),
        ),
    )


class MovieBookingSeat(Base):
    __tablename__ = "movie_booking_seats"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    booking_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_bookings.id", ondelete="CASCADE"), nullable=False)
    seat_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_seats.id", ondelete="RESTRICT"), nullable=False)
    seat_label_snapshot: Mapped[str] = mapped_column(String(16), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    booking: Mapped[MovieBooking] = relationship(back_populates="seats")

    __table_args__ = (
        UniqueConstraint("booking_id", "seat_id", name=conv("uq_movie_booking_seats_booking_seat")),
        CheckConstraint("unit_price > 0", name=conv("ck_movie_booking_seats_positive_price")),
    )


class MovieSeatLock(Base):
    """One row per held or confirmed seat; PK is the concurrency guard."""

    __tablename__ = "movie_seat_locks"

    seat_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_seats.id", ondelete="CASCADE"), primary_key=True)
    booking_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_bookings.id", ondelete="CASCADE"), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_movie_seat_locks_booking", "booking_id"),
    )


class MoviePayment(Base):
    __tablename__ = "movie_payments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    booking_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_bookings.id", ondelete="RESTRICT"), nullable=False, unique=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    provider: Mapped[str] = mapped_column(String(24), nullable=False, default="mock")
    provider_reference: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="success")
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    booking: Mapped[MovieBooking] = relationship(back_populates="payment")
    refunds: Mapped[list["MovieRefund"]] = relationship(back_populates="payment", cascade="all, delete-orphan")

    __table_args__ = (
        CheckConstraint("amount > 0", name=conv("ck_movie_payments_positive_amount")),
        CheckConstraint("provider = 'mock' AND is_simulated", name=conv("ck_movie_payments_test_mode_only")),
        CheckConstraint("status IN ('success','refunded')", name=conv("ck_movie_payments_valid_status")),
    )


class MovieRefund(Base):
    __tablename__ = "movie_refunds"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid())
    payment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("movie_payments.id", ondelete="RESTRICT"), nullable=False, unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(160), nullable=False)
    provider_reference: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="success")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    payment: Mapped[MoviePayment] = relationship(back_populates="refunds")

    __table_args__ = (
        CheckConstraint("amount > 0", name=conv("ck_movie_refunds_positive_amount")),
        CheckConstraint("status IN ('success','failed')", name=conv("ck_movie_refunds_valid_status")),
    )
