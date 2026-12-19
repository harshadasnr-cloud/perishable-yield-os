"""Add customer booking idempotency and Movies inventory.

Revision ID: 1c34a11c0001
Revises: 1b01c0ffee03

This migration is additive. It has not been applied to any database.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "1c34a11c0001"
down_revision: Union[str, Sequence[str], None] = "1b01c0ffee03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("reservations", sa.Column("capacity_window_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_reservations_capacity_window_id_capacity_windows",
        "reservations", "capacity_windows", ["capacity_window_id"], ["id"], ondelete="RESTRICT",
    )
    op.add_column("reservations", sa.Column("idempotency_key", sa.String(128), nullable=True))
    op.create_index(
        "uq_reservations_consumer_idempotency", "reservations",
        ["consumer_id", "idempotency_key"], unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "ix_reservations_pending_expiry", "reservations", ["expires_at", "id"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.add_column("payment_transactions", sa.Column("idempotency_key", sa.String(128), nullable=True))
    op.create_unique_constraint("uq_payment_transactions_idempotency_key", "payment_transactions", ["idempotency_key"])

    op.create_table(
        "movies",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("synopsis", sa.Text(), nullable=True),
        sa.Column("language", sa.String(40), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("rating", sa.String(16), nullable=True),
        sa.Column("genre", sa.String(100), nullable=True),
        sa.Column("poster_url", sa.String(1000), nullable=True),
        sa.Column("status", sa.String(16), server_default=sa.text("'active'"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("duration_minutes > 0", name="ck_movies_duration_positive"),
        sa.CheckConstraint("status IN ('active','inactive')", name="ck_movies_valid_status"),
        sa.PrimaryKeyConstraint("id", name="pk_movies"),
    )
    op.create_index("ix_movies_title", "movies", ["title"])

    op.create_table(
        "cinemas",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], name="fk_cinemas_store_id_stores", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_cinemas"),
        sa.UniqueConstraint("store_id", name="uq_cinemas_store_id"),
    )

    op.create_table(
        "movie_showtimes",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("cinema_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("movie_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("base_price", sa.Numeric(10, 2), nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'scheduled'"), nullable=False),
        sa.CheckConstraint("ends_at > starts_at", name="ck_movie_showtimes_valid_period"),
        sa.CheckConstraint("base_price > 0", name="ck_movie_showtimes_positive_price"),
        sa.CheckConstraint("status IN ('scheduled','cancelled','completed')", name="ck_movie_showtimes_valid_status"),
        sa.ForeignKeyConstraint(["cinema_id"], ["cinemas.id"], name="fk_movie_showtimes_cinema_id_cinemas", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["movie_id"], ["movies.id"], name="fk_movie_showtimes_movie_id_movies", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_movie_showtimes"),
    )
    op.create_index("ix_movie_showtimes_cinema_starts", "movie_showtimes", ["cinema_id", "starts_at"])

    op.create_table(
        "movie_seats",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("showtime_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seat_label", sa.String(16), nullable=False),
        sa.Column("seat_class", sa.String(24), nullable=False),
        sa.Column("price_surcharge", sa.Numeric(10, 2), nullable=False),
        sa.Column("is_blocked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.CheckConstraint("price_surcharge >= 0", name="ck_movie_seats_nonnegative_surcharge"),
        sa.ForeignKeyConstraint(["showtime_id"], ["movie_showtimes.id"], name="fk_movie_seats_showtime_id_movie_showtimes", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_movie_seats"),
        sa.UniqueConstraint("showtime_id", "seat_label", name="uq_movie_seats_showtime_label"),
    )

    op.create_table(
        "movie_bookings",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("consumer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("showtime_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("booking_code", sa.String(40), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("total_amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("total_amount > 0", name="ck_movie_bookings_positive_amount"),
        sa.CheckConstraint("status IN ('pending','confirmed','cancelled','expired','redeemed')", name="ck_movie_bookings_valid_status"),
        sa.ForeignKeyConstraint(["consumer_id"], ["consumers.id"], name="fk_movie_bookings_consumer_id_consumers", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["showtime_id"], ["movie_showtimes.id"], name="fk_movie_bookings_showtime_id_movie_showtimes", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_movie_bookings"),
        sa.UniqueConstraint("booking_code", name="uq_movie_bookings_booking_code"),
        sa.UniqueConstraint("consumer_id", "idempotency_key", name="uq_movie_bookings_consumer_idem"),
    )
    op.create_index("ix_movie_bookings_consumer_created", "movie_bookings", ["consumer_id", "created_at"])
    op.create_index(
        "ix_movie_bookings_pending_expiry", "movie_bookings", ["expires_at", "id"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "movie_booking_seats",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("booking_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seat_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("seat_label_snapshot", sa.String(16), nullable=False),
        sa.Column("unit_price", sa.Numeric(10, 2), nullable=False),
        sa.CheckConstraint("unit_price > 0", name="ck_movie_booking_seats_positive_price"),
        sa.ForeignKeyConstraint(["booking_id"], ["movie_bookings.id"], name="fk_movie_booking_seats_booking_id_movie_bookings", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["seat_id"], ["movie_seats.id"], name="fk_movie_booking_seats_seat_id_movie_seats", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_movie_booking_seats"),
        sa.UniqueConstraint("booking_id", "seat_id", name="uq_movie_booking_seats_booking_seat"),
    )

    op.create_table(
        "movie_seat_locks",
        sa.Column("seat_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("booking_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["booking_id"], ["movie_bookings.id"], name="fk_movie_seat_locks_booking_id_movie_bookings", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["seat_id"], ["movie_seats.id"], name="fk_movie_seat_locks_seat_id_movie_seats", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("seat_id", name="pk_movie_seat_locks"),
    )
    op.create_index("ix_movie_seat_locks_booking", "movie_seat_locks", ["booking_id"])

    op.create_table(
        "movie_payments",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("booking_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("provider", sa.String(24), nullable=False),
        sa.Column("provider_reference", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_movie_payments_positive_amount"),
        sa.CheckConstraint("provider = 'mock' AND is_simulated", name="ck_movie_payments_test_mode_only"),
        sa.CheckConstraint("status IN ('success','refunded')", name="ck_movie_payments_valid_status"),
        sa.ForeignKeyConstraint(["booking_id"], ["movie_bookings.id"], name="fk_movie_payments_booking_id_movie_bookings", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_movie_payments"),
        sa.UniqueConstraint("booking_id", name="uq_movie_payments_booking_id"),
        sa.UniqueConstraint("idempotency_key", name="uq_movie_payments_idempotency_key"),
        sa.UniqueConstraint("provider_reference", name="uq_movie_payments_provider_reference"),
    )
    op.create_table(
        "movie_refunds",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("reason", sa.String(160), nullable=False),
        sa.Column("provider_reference", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_movie_refunds_positive_amount"),
        sa.CheckConstraint("status IN ('success','failed')", name="ck_movie_refunds_valid_status"),
        sa.ForeignKeyConstraint(["payment_id"], ["movie_payments.id"], name="fk_movie_refunds_payment_id_movie_payments", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_movie_refunds"),
        sa.UniqueConstraint("payment_id", name="uq_movie_refunds_payment_id"),
        sa.UniqueConstraint("provider_reference", name="uq_movie_refunds_provider_reference"),
    )


def downgrade() -> None:
    op.drop_table("movie_refunds")
    op.drop_table("movie_payments")
    op.drop_index("ix_movie_seat_locks_booking", table_name="movie_seat_locks")
    op.drop_table("movie_seat_locks")
    op.drop_table("movie_booking_seats")
    op.drop_index("ix_movie_bookings_consumer_created", table_name="movie_bookings")
    op.drop_index("ix_movie_bookings_pending_expiry", table_name="movie_bookings")
    op.drop_table("movie_bookings")
    op.drop_table("movie_seats")
    op.drop_index("ix_movie_showtimes_cinema_starts", table_name="movie_showtimes")
    op.drop_table("movie_showtimes")
    op.drop_table("cinemas")
    op.drop_index("ix_movies_title", table_name="movies")
    op.drop_table("movies")
    op.drop_constraint("uq_payment_transactions_idempotency_key", "payment_transactions", type_="unique")
    op.drop_column("payment_transactions", "idempotency_key")
    op.drop_index("uq_reservations_consumer_idempotency", table_name="reservations")
    op.drop_index("ix_reservations_pending_expiry", table_name="reservations")
    op.drop_column("reservations", "idempotency_key")
    op.drop_constraint("fk_reservations_capacity_window_id_capacity_windows", "reservations", type_="foreignkey")
    op.drop_column("reservations", "capacity_window_id")
