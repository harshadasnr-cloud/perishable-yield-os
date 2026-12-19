"""Identity and access models."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
#from app.models.agent import AgentRun  # noqa: E402
from app.database.base import Base
from app.database.postgis import geography_point_column
# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------


class User(Base):
    """Authentication identity for merchant owners, staff, and ops admins.

    Consumers are stored in the separate ``consumers`` table and do NOT have
    a ``User`` row unless they also operate a merchant account.
    """

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    email_hmac: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="Salted HMAC-SHA256 of lowercase email. Never store plaintext.",
    )
    email_hmac_key_id: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        comment="HMAC key version for email_hmac; null on legacy rows until verified backfill.",
    )
    email_encrypted: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="AES-256-GCM encrypted email for transactional use. Nulled on DPDPA erasure.",
    )
    password_hash: Mapped[str | None] = mapped_column(
        String(256),
        nullable=True,
        comment="Argon2id hash. Nullable for OAuth-only accounts.",
    )
    full_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Display name. Redacted on account deletion.",
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_ops_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_login_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    # relationships
    memberships: Mapped[list["MerchantMembership"]] = relationship(
        "MerchantMembership",
        back_populates="user",
        foreign_keys="MerchantMembership.user_id",
    )
    consumer: Mapped["Consumer | None"] = relationship(
        "Consumer", back_populates="user", uselist=False, lazy="raise"
    )
    email_aliases: Mapped[list["UserEmailAlias"]] = relationship(
        "UserEmailAlias", back_populates="user", cascade="all, delete-orphan", lazy="raise"
    )

    __table_args__ = (
        UniqueConstraint("email_hmac", name="uq_users_email_hmac"),
    )


# ---------------------------------------------------------------------------
# Merchant
# ---------------------------------------------------------------------------

_MERCHANT_VERTICAL_VALUES = (
    "restaurant",
    "hotel",
    "cinema",
    "event",
    "salon",
    "multi",
)
_MERCHANT_KYB_STATUS_VALUES = ("pending", "simulated_verified", "verified", "rejected")
_MERCHANT_KYB_MODE_VALUES = ("simulated", "live")
_MERCHANT_POS_PROVIDER_VALUES = (
    "none",
    "manual",
    "simulated_pos",
    "petpooja",
    "urbanpiper",
    "custom_webhook",
)
_MERCHANT_STATUS_VALUES = ("onboarding", "active", "suspended")


class Merchant(Base):
    """Legal business entity that owns one or more stores."""

    __tablename__ = "merchants"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    brand_name: Mapped[str] = mapped_column(String(255), nullable=False)
    gstin: Mapped[str | None] = mapped_column(
        String(15),
        nullable=True,
        comment="15-char GST identification number. Unique when set.",
    )
    fssai_license_no: Mapped[str | None] = mapped_column(
        String(14),
        nullable=True,
        comment="Required for F&B verticals only.",
    )
    kyb_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    kyb_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="simulated"
    )
    vertical: Mapped[str] = mapped_column(
        String(32), nullable=False, default="restaurant"
    )
    pos_provider: Mapped[str] = mapped_column(
        String(64), nullable=False, default="none"
    )
    webhook_secret_hash: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        comment="Hashed HMAC signing secret for inbound webhooks.",
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="onboarding"
    )
    trust_score: Mapped[float] = mapped_column(
        Numeric(4, 3), nullable=False, default=1.000
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # relationships
    memberships: Mapped[list["MerchantMembership"]] = relationship(
        "MerchantMembership", back_populates="merchant"
    )
    stores: Mapped[list["Store"]] = relationship("Store", back_populates="merchant")
    agent_runs: Mapped[list["AgentRun"]] = relationship(  # type: ignore[name-defined]
        "AgentRun", back_populates="merchant"
    )

    __table_args__ = (
                Index(
                    "uq_merchants_gstin",
                    "gstin",
                    unique=True,
                    postgresql_where=text("gstin IS NOT NULL"),
                ),
        CheckConstraint(
            f"kyb_status IN {_MERCHANT_KYB_STATUS_VALUES!r}".replace("[", "(").replace("]", ")"),
            name="kyb_status",
        ),
        CheckConstraint(
            f"kyb_mode IN {_MERCHANT_KYB_MODE_VALUES!r}".replace("[", "(").replace("]", ")"),
            name="kyb_mode",
        ),
        CheckConstraint(
            f"vertical IN {_MERCHANT_VERTICAL_VALUES!r}".replace("[", "(").replace("]", ")"),
            name="vertical",
        ),
        CheckConstraint(
            f"status IN {_MERCHANT_STATUS_VALUES!r}".replace("[", "(").replace("]", ")"),
            name="status",
        ),
    )


# ---------------------------------------------------------------------------
# MerchantMembership
# ---------------------------------------------------------------------------

_MEMBERSHIP_ROLE_VALUES = ("owner", "manager", "staff", "viewer")


class MerchantMembership(Base):
    """Maps users to merchants with an explicit role for RBAC."""

    __tablename__ = "merchant_memberships"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    merchant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("merchants.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="staff")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # relationships
    user: Mapped["User"] = relationship(
        "User", back_populates="memberships", foreign_keys=[user_id]
    )
    merchant: Mapped["Merchant"] = relationship(
        "Merchant", back_populates="memberships"
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id", "merchant_id", name="uq_merchant_memberships_user_merchant"
        ),
        CheckConstraint(
            f"role IN {_MEMBERSHIP_ROLE_VALUES!r}".replace("[", "(").replace("]", ")"),
            name="role",
        ),
    )


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------

_STORE_VERTICAL_VALUES = _MERCHANT_VERTICAL_VALUES


class Store(Base):
    """Physical location owned by a merchant where capacity is offered."""

    __tablename__ = "stores"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    merchant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("merchants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_code: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        comment="Merchant-scoped unique reference code.",
    )
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    vertical: Mapped[str] = mapped_column(
        String(32), nullable=False, default="restaurant"
    )
    # PostGIS spatial column — GIST index created by GeoAlchemy2 automatically
    location = mapped_column(
        geography_point_column(nullable=False),
        nullable=False,
        comment="WGS84 GEOGRAPHY(POINT, 4326). Never stores live consumer coordinates.",
    )
    geohash_7: Mapped[str | None] = mapped_column(
        String(12),
        nullable=True,
        comment="7-character geohash (~150 m cell). Maintained by application on insert/update.",
    )
    address_line: Mapped[str | None] = mapped_column(String(512), nullable=True)
    city: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pincode: Mapped[str | None] = mapped_column(
        String(6),
        nullable=True,
        comment="Indian 6-digit PIN code.",
    )
    state_code: Mapped[str | None] = mapped_column(
        String(3),
        nullable=True,
        comment="ISO 3166-2:IN state code e.g. KA, MH.",
    )
    operating_hours_ist: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        comment='Per-weekday open/close in IST. e.g. {"mon": {"open": "09:00", "close": "22:00"}}',
    )
    max_concurrent_checkins: Mapped[int] = mapped_column(
        Integer, nullable=False, default=20
    )
    default_min_margin_pct: Mapped[float] = mapped_column(
        Numeric(5, 2), nullable=False, default=15.00
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # relationships
    merchant: Mapped["Merchant"] = relationship("Merchant", back_populates="stores")
    capacity_resources: Mapped[list["CapacityResource"]] = relationship(  # type: ignore[name-defined]
        "CapacityResource", back_populates="store"
    )
    flash_offers: Mapped[list["FlashOffer"]] = relationship(  # type: ignore[name-defined]
        "FlashOffer", back_populates="store"
    )

    __table_args__ = (
        UniqueConstraint(
            "merchant_id", "store_code", name="uq_stores_merchant_id_store_code"
        ),
        CheckConstraint(
            f"vertical IN {_STORE_VERTICAL_VALUES!r}".replace("[", "(").replace("]", ")"),
            name="vertical",
        ),
        CheckConstraint(
            "max_concurrent_checkins > 0",
            name="max_concurrent_checkins_positive",
        ),
        CheckConstraint(
            "default_min_margin_pct >= 0",
            name="default_min_margin_pct_non_negative",
        ),
    )


# Deferred import to avoid circular references at module load time
#from app.models.agent import AgentRun  # noqa: E402
#from app.models.capacity import CapacityResource  # noqa: E402
#from app.models.offer import FlashOffer  # noqa: E402
