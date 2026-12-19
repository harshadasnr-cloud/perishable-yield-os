
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint, ForeignKey, Integer, String,
    DateTime, UniqueConstraint
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database.base import Base


class CapacityResource(Base):
    __tablename__ = "capacity_resources"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    unit: Mapped[str] = mapped_column(String(30), nullable=False, default="unit")
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    store = relationship("Store", back_populates="capacity_resources")
    windows = relationship("CapacityWindow", back_populates="resource")

    __table_args__ = (
        CheckConstraint(
            "resource_type IN ('table','room','seat','ticket','appointment','other')",
            name="resource_type_valid",
        ),
    )


class CapacityWindow(Base):
    __tablename__ = "capacity_windows"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capacity_resources.id", ondelete="CASCADE"),
        nullable=False,
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    available_capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    resource = relationship("CapacityResource", back_populates="windows")

    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="valid_time_window"),
        CheckConstraint("total_capacity > 0", name="positive_total_capacity"),
        CheckConstraint(
            "available_capacity >= 0 AND available_capacity <= total_capacity",
            name="valid_available_capacity",
        ),
    )


class CapacityAllocation(Base):
    __tablename__ = "capacity_allocations"

    reservation = relationship("Reservation", back_populates="allocation")
    

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    window_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("capacity_windows.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reservation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reservations.id", ondelete="CASCADE"),
        nullable=False,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="held")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    __table_args__ = (
        CheckConstraint("quantity > 0", name="positive_allocation"),
        CheckConstraint(
            "status IN ('held','confirmed','released','redeemed')",
            name="allocation_status_valid",
        ),
        UniqueConstraint("reservation_id", name="uq_capacity_allocation_reservation"),
    )
