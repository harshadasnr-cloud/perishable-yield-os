
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Integer,
    Numeric, String, Text
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database.base import Base


class FlashOffer(Base):
    __tablename__ = "flash_offers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    original_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    offer_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    discount_percent: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    quantity_available: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_reserved: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    store = relationship("Store", back_populates="flash_offers")
    reservations = relationship("Reservation", back_populates="offer")

    __table_args__ = (
        CheckConstraint("original_price > 0", name="positive_original_price"),
        CheckConstraint("offer_price > 0 AND offer_price <= original_price", name="valid_offer_price"),
        CheckConstraint("quantity_available > 0", name="positive_offer_quantity"),
        CheckConstraint("quantity_reserved >= 0 AND quantity_reserved <= quantity_available", name="valid_reserved_quantity"),
        CheckConstraint("expires_at > starts_at", name="valid_offer_period"),
        CheckConstraint("status IN ('draft', 'active', 'paused', 'sold_out', 'expired', 'cancelled')", name="valid_offer_status"),
    )
