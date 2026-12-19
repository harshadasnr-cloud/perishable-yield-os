"""Identity aliases and durable email OTP persistence models."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.schema import conv
from sqlalchemy.sql import func

from app.database.base import Base


class UserEmailAlias(Base):
    """Versioned keyed email digest used to resolve a User during key rotation."""

    __tablename__ = "user_email_aliases"

    key_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email_hmac: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE", name="fk_user_email_aliases_user_id_users"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )

    user: Mapped["User"] = relationship("User", back_populates="email_aliases")

    __table_args__ = (Index("ix_user_email_aliases_user_id", "user_id"),)


class AuthEmailOtpChallenge(Base):
    """Persisted one-time email authentication challenge; contains no plaintext OTP."""

    __tablename__ = "auth_email_otp_challenges"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    email_hmac_key_id: Mapped[str] = mapped_column(String(32), nullable=False)
    email_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    code_digest_key_id: Mapped[str] = mapped_column(String(32), nullable=False)
    code_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default=text("'pending_delivery'")
    )
    failed_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(nullable=True)
    delivery_failed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    outbox: Mapped["AuthEmailOutbox | None"] = relationship(
        "AuthEmailOutbox", back_populates="challenge", uselist=False, lazy="raise"
    )
    active_email_claims: Mapped[list["AuthEmailOtpActiveEmailClaim"]] = relationship(
        "AuthEmailOtpActiveEmailClaim", back_populates="challenge", lazy="raise"
    )

    __table_args__ = (
        CheckConstraint(
            "state IN ('pending_delivery','active','consumed','superseded','expired','delivery_failed')",
            name=conv("ck_auth_email_otp_challenges_valid_state"),
        ),
        CheckConstraint(
            "failed_attempts BETWEEN 0 AND 5",
            name=conv("ck_auth_email_otp_challenges_valid_failed_attempts"),
        ),
        CheckConstraint(
            "expires_at > created_at",
            name=conv("ck_auth_email_otp_challenges_valid_expiry"),
        ),
        CheckConstraint(
            "(state = 'consumed') = (consumed_at IS NOT NULL)",
            name=conv("ck_auth_email_otp_challenges_consumed_timestamp_matches_state"),
        ),
        CheckConstraint(
            "(state = 'superseded') = (superseded_at IS NOT NULL)",
            name=conv("ck_auth_email_otp_challenges_superseded_timestamp_matches_state"),
        ),
        CheckConstraint(
            "(state = 'expired') = (expired_at IS NOT NULL)",
            name=conv("ck_auth_email_otp_challenges_expired_timestamp_matches_state"),
        ),
        CheckConstraint(
            "(state = 'delivery_failed') = (delivery_failed_at IS NOT NULL)",
            name=conv("ck_otp_ch_delivery_failed_at"),
        ),
        CheckConstraint(
            "(state = 'active' AND activated_at IS NOT NULL) OR "
            "(state IN ('consumed','superseded') AND activated_at IS NOT NULL) OR "
            "(state IN ('pending_delivery','delivery_failed') AND activated_at IS NULL) OR "
            "state = 'expired'",
            name=conv("ck_auth_email_otp_challenges_activation_timestamp_matches_state"),
        ),
        Index(
            "ix_auth_email_otp_challenges_email_created",
            "email_hmac_key_id",
            "email_hmac",
            "created_at",
        ),
        Index("ix_auth_email_otp_challenges_expires_at", "expires_at"),
    )


class AuthEmailOutbox(Base):
    """Encrypted, retryable delivery job for an OTP challenge."""

    __tablename__ = "auth_email_outbox"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    challenge_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "auth_email_otp_challenges.id",
            ondelete="CASCADE",
            name="fk_auth_email_outbox_challenge_id_auth_email_otp_challenges",
        ),
        nullable=False,
    )
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'queued'")
    )
    attempt_count: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("0")
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(nullable=True)
    lease_owner: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    lease_generation: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    provider_idempotency_key: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    provider_message_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    payload_key_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payload_format_version: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("1")
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now(), onupdate=func.now()
    )
    terminal_at: Mapped[datetime | None] = mapped_column(nullable=True)

    challenge: Mapped[AuthEmailOtpChallenge] = relationship(
        "AuthEmailOtpChallenge", back_populates="outbox", lazy="raise"
    )

    __table_args__ = (
        UniqueConstraint("challenge_id", name="uq_auth_email_outbox_challenge_id"),
        UniqueConstraint(
            "provider_idempotency_key",
            name="uq_auth_email_outbox_provider_idempotency_key",
        ),
        CheckConstraint(
            "state IN ('queued','leased','retry_wait','sent','failed','canceled','expired')",
            name=conv("ck_auth_email_outbox_valid_state"),
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name=conv("ck_auth_email_outbox_nonnegative_attempt_count"),
        ),
        CheckConstraint(
            "lease_generation >= 0",
            name=conv("ck_auth_email_outbox_nonnegative_lease_generation"),
        ),
        CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name=conv("ck_auth_email_outbox_lease_fields_match"),
        ),
        CheckConstraint(
            "(state = 'leased' AND lease_owner IS NOT NULL) OR "
            "(state IN ('queued','retry_wait') AND lease_owner IS NULL) OR "
            "(state IN ('sent','failed','canceled','expired') AND lease_owner IS NULL)",
            name=conv("ck_auth_email_outbox_lease_matches_state"),
        ),
        CheckConstraint(
            "(state IN ('queued','leased','retry_wait') AND payload_ciphertext IS NOT NULL AND payload_key_id IS NOT NULL) OR "
            "(state IN ('sent','failed','canceled','expired') AND payload_ciphertext IS NULL AND payload_key_id IS NULL)",
            name=conv("ck_auth_email_outbox_payload_matches_state"),
        ),
        CheckConstraint(
            "(state IN ('sent','failed','canceled','expired') AND terminal_at IS NOT NULL) OR "
            "(state IN ('queued','leased','retry_wait') AND terminal_at IS NULL)",
            name=conv("ck_auth_email_outbox_terminal_timestamp_matches_state"),
        ),
        CheckConstraint(
            "payload_format_version > 0",
            name=conv("ck_auth_email_outbox_positive_payload_format_version"),
        ),
        Index(
            "ix_auth_email_outbox_state_next_attempt",
            "state",
            "next_attempt_at",
        ),
        Index(
            "ix_auth_email_outbox_state_lease_expiry",
            "state",
            "lease_expires_at",
        ),
        Index("ix_auth_email_outbox_terminal_at", "terminal_at"),
    )


class AuthEmailOtpActiveEmailClaim(Base):
    """Versioned aliases held while one logical email challenge is active."""

    __tablename__ = "auth_email_otp_active_email_claims"

    key_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email_hmac: Mapped[str] = mapped_column(String(64), primary_key=True)
    challenge_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "auth_email_otp_challenges.id",
            ondelete="CASCADE",
            name="fk_otp_claim_challenge",
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )

    challenge: Mapped[AuthEmailOtpChallenge] = relationship(
        "AuthEmailOtpChallenge", back_populates="active_email_claims", lazy="raise"
    )

    __table_args__ = (
        UniqueConstraint(
            "challenge_id",
            "key_id",
            name="uq_auth_email_otp_active_claim_challenge_key",
        ),
        Index(
            "ix_auth_email_otp_active_email_claims_challenge_id", "challenge_id"
        ),
    )


class AuthRateLimitEvent(Base):
    """Pseudonymous PostgreSQL event supporting rolling-window rate limits."""

    __tablename__ = "auth_rate_limit_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    event_group_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    scope: Mapped[str] = mapped_column(String(24), nullable=False)
    identifier_key_id: Mapped[str] = mapped_column(String(32), nullable=False)
    identifier_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "scope IN ('email_request','ip_request','ip_verify')",
            name=conv("ck_auth_rate_limit_events_valid_scope"),
        ),
        UniqueConstraint(
            "event_group_id",
            "scope",
            "identifier_key_id",
            name="uq_auth_rate_limit_event_group_scope_key",
        ),
        Index(
            "ix_auth_rate_limit_events_scope_identifier_time",
            "scope",
            "identifier_key_id",
            "identifier_hmac",
            "occurred_at",
        ),
        Index("ix_auth_rate_limit_events_occurred_at", "occurred_at"),
    )
