"""Consumer identity and DPDPA consent models."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.database.base import Base

_CONSUMER_STATUS_VALUES = ("active", "throttled", "blocked")


class Consumer(Base):
    """Demand-side participant who discovers and claims flash offers.

    PII policy:
    - ``phone_hmac``: salted HMAC-SHA256 — the only permanent identity anchor.
    - ``phone_encrypted``: AES-256-GCM — nulled on DPDPA erasure (deferred KMS, MVP uses hmac only).
    - Live GPS coordinates are NEVER stored here. Use ephemeral Redis (TTL 300 s).
    - ``home_geohash_6`` stores only a coarse neighbourhood cell (~1.2 km).
    """

    __tablename__ = "consumers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL", name="fk_consumers_user_id_users"),
        nullable=True,
    )
    pseudo_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="Stable pseudonymous ID exposed to AI agents and analytics.",
    )
    phone_hmac: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="Unique salted HMAC-SHA256 of E.164 phone (+91...). Identity anchor.",
    )
    phone_encrypted: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="AES-256-GCM encrypted phone. MVP: may be null. Nulled on DPDPA erasure.",
    )
    dietary_preferences: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text),
        nullable=True,
        comment="e.g. ['veg_only', 'eggless', 'jain_friendly']. GIN indexed.",
    )
    preferred_categories: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text),
        nullable=True,
        comment="Category affinities. GIN indexed.",
    )
    preferred_verticals: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text),
        nullable=True,
        comment="e.g. ['restaurant', 'salon'].",
    )
    home_geohash_6: Mapped[str | None] = mapped_column(
        String(8),
        nullable=True,
        comment="~1.2 km neighbourhood cell. Never exact GPS.",
    )
    trust_score: Mapped[float] = mapped_column(
        Numeric(4, 3), nullable=False, default=1.000,
        comment="Anti-abuse signal. Degraded by Feedback Agent on no-shows.",
    )
    no_show_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="active"
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # relationships
    consents: Mapped[list["ConsumerConsent"]] = relationship(
        "ConsumerConsent", back_populates="consumer"
    )
    reservations: Mapped[list["Reservation"]] = relationship(  # type: ignore[name-defined]
        "Reservation", back_populates="consumer"
    )
    user: Mapped["User | None"] = relationship(
        "User", back_populates="consumer", lazy="raise"
    )

    __table_args__ = (
        UniqueConstraint("pseudo_id", name="uq_consumers_pseudo_id"),
        UniqueConstraint("phone_hmac", name="uq_consumers_phone_hmac"),
        Index(
            "uq_consumers_user_id",
            "user_id",
            unique=True,
            postgresql_where=(user_id.is_not(None)),
        ),
        CheckConstraint(
            f"status IN {_CONSUMER_STATUS_VALUES!r}".replace("[", "(").replace("]", ")"),
            name="status",
        ),
        CheckConstraint("trust_score BETWEEN 0 AND 1", name="trust_score_range"),
        CheckConstraint("no_show_count >= 0", name="no_show_count_non_negative"),
    )


class ConsumerConsent(Base):
    """Append-style DPDPA consent history.

    Each row is an immutable grant or revocation event. Active consent is
    the latest row per ``(consumer_id, policy_version)`` where ``revoked_at IS NULL``.

    Do NOT UPDATE existing rows — always INSERT a new record.
    """

    __tablename__ = "consumer_consents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    consumer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("consumers.id", ondelete="CASCADE"),
        nullable=False,
    )
    policy_version: Mapped[str] = mapped_column(
        String(32), nullable=False, comment="e.g. dpdpa-2026-v1"
    )
    geo_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        comment="Required for proximity matching.",
    )
    push_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        comment="Required for FCM push notifications.",
    )
    whatsapp_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        comment="Required for WhatsApp alerts.",
    )
    quiet_hours_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True,
        comment="Block notifications 22:30–07:30 IST unless overridden.",
    )
    late_night_opt_in: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False,
        comment="Explicit opt-in to clearance-sale late-night alerts.",
    )
    granted_at: Mapped[datetime] = mapped_column(nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    ip_address_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True,
        comment="Hashed IP of consent grant for audit proof.",
    )
    # No updated_at — append-only by design.

    # relationships
    consumer: Mapped["Consumer"] = relationship("Consumer", back_populates="consents")


# Deferred imports to avoid circular references
#from app.models.reservation import Reservation  # noqa: E402
