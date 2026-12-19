
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Integer, String, Index, text
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database.base import Base


class Reservation(Base):
    __tablename__ = "reservations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    consumer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("consumers.id", ondelete="RESTRICT"), nullable=False
    )
    offer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("flash_offers.id", ondelete="RESTRICT"), nullable=False
    )
    capacity_window_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capacity_windows.id", ondelete="RESTRICT"),
        nullable=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reservation_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    reserved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    consumer = relationship("Consumer", back_populates="reservations")
    offer = relationship("FlashOffer", back_populates="reservations")
    payment = relationship("PaymentTransaction", back_populates="reservation", uselist=False)
    allocation = relationship("CapacityAllocation", back_populates="reservation", uselist=False)

    __table_args__ = (
        CheckConstraint("quantity > 0", name="positive_reservation_quantity"),
        CheckConstraint("status IN ('pending', 'confirmed', 'cancelled', 'expired', 'redeemed')", name="valid_reservation_status"),
        Index(
            "uq_reservations_consumer_idempotency",
            "consumer_id",
            "idempotency_key",
            unique=True,
            postgresql_where=(idempotency_key.is_not(None)),
        ),
        Index(
            "ix_reservations_pending_expiry", "expires_at", "id",
            postgresql_where=text("status = 'pending'"),
        ),
    )
