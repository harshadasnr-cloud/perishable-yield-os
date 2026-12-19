"""add Phase 1B identity aliases and OTP persistence

Revision ID: 1b01c0ffee01
Revises: cfdf3bb889c2
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "1b01c0ffee01"
down_revision: Union[str, Sequence[str], None] = "cfdf3bb889c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "email_hmac_key_id",
            sa.String(length=32),
            nullable=True,
            comment="HMAC key version for email_hmac; null on legacy rows until verified backfill.",
        ),
    )
    op.add_column("consumers", sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_consumers_user_id_users",
        "consumers",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "uq_consumers_user_id",
        "consumers",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL"),
    )

    op.create_table(
        "user_email_aliases",
        sa.Column("key_id", sa.String(32), nullable=False),
        sa.Column("email_hmac", sa.String(64), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_user_email_aliases_user_id_users", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("key_id", "email_hmac", name="pk_user_email_aliases"),
    )
    op.create_index("ix_user_email_aliases_user_id", "user_email_aliases", ["user_id"])

    op.create_table(
        "auth_email_otp_challenges",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email_hmac_key_id", sa.String(32), nullable=False),
        sa.Column("email_hmac", sa.String(64), nullable=False),
        sa.Column("code_digest_key_id", sa.String(32), nullable=False),
        sa.Column("code_digest", sa.String(64), nullable=False),
        sa.Column("state", sa.String(24), server_default=sa.text("'pending_delivery'"), nullable=False),
        sa.Column("failed_attempts", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivery_failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('pending_delivery','active','consumed','superseded','expired','delivery_failed')",
            name="ck_auth_email_otp_challenges_valid_state",
        ),
        sa.CheckConstraint("failed_attempts BETWEEN 0 AND 5", name="ck_auth_email_otp_challenges_valid_failed_attempts"),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_email_otp_challenges_valid_expiry"),
        sa.CheckConstraint(
            "(state = 'consumed') = (consumed_at IS NOT NULL)",
            name="ck_auth_email_otp_challenges_consumed_timestamp_matches_state",
        ),
        sa.CheckConstraint(
            "(state = 'superseded') = (superseded_at IS NOT NULL)",
            name="ck_auth_email_otp_challenges_superseded_timestamp_matches_state",
        ),
        sa.CheckConstraint(
            "(state = 'expired') = (expired_at IS NOT NULL)",
            name="ck_auth_email_otp_challenges_expired_timestamp_matches_state",
        ),
        sa.CheckConstraint(
            "(state = 'delivery_failed') = (delivery_failed_at IS NOT NULL)",
            name="ck_otp_ch_delivery_failed_at",
        ),
        sa.CheckConstraint(
            "(state = 'active' AND activated_at IS NOT NULL) OR "
            "(state IN ('consumed','superseded') AND activated_at IS NOT NULL) OR "
            "(state IN ('pending_delivery','delivery_failed') AND activated_at IS NULL) OR "
            "state = 'expired'",
            name="ck_auth_email_otp_challenges_activation_timestamp_matches_state",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_auth_email_otp_challenges"),
    )
    op.create_index(
        "ix_auth_email_otp_challenges_email_created",
        "auth_email_otp_challenges",
        ["email_hmac_key_id", "email_hmac", "created_at"],
    )
    op.create_index(
        "ix_auth_email_otp_challenges_expires_at",
        "auth_email_otp_challenges",
        ["expires_at"],
    )

    op.create_table(
        "auth_email_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("challenge_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("state", sa.String(16), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("attempt_count", sa.SmallInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_owner", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("lease_generation", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provider_idempotency_key", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("provider_message_ref", sa.String(255), nullable=True),
        sa.Column("payload_ciphertext", sa.LargeBinary(), nullable=True, comment="AES-256-GCM envelope; no plaintext recipient or OTP."),
        sa.Column("payload_key_id", sa.String(32), nullable=True),
        sa.Column("payload_format_version", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("terminal_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued','leased','retry_wait','sent','failed','canceled','expired')",
            name="ck_auth_email_outbox_valid_state",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_auth_email_outbox_nonnegative_attempt_count"),
        sa.CheckConstraint("lease_generation >= 0", name="ck_auth_email_outbox_nonnegative_lease_generation"),
        sa.CheckConstraint(
            "(lease_owner IS NULL) = (lease_expires_at IS NULL)",
            name="ck_auth_email_outbox_lease_fields_match",
        ),
        sa.CheckConstraint(
            "(state = 'leased' AND lease_owner IS NOT NULL) OR "
            "(state IN ('queued','retry_wait') AND lease_owner IS NULL) OR "
            "(state IN ('sent','failed','canceled','expired') AND lease_owner IS NULL)",
            name="ck_auth_email_outbox_lease_matches_state",
        ),
        sa.CheckConstraint(
            "(state IN ('queued','leased','retry_wait') AND payload_ciphertext IS NOT NULL AND payload_key_id IS NOT NULL) OR "
            "(state IN ('sent','failed','canceled','expired') AND payload_ciphertext IS NULL AND payload_key_id IS NULL)",
            name="ck_auth_email_outbox_payload_matches_state",
        ),
        sa.CheckConstraint(
            "(state IN ('sent','failed','canceled','expired') AND terminal_at IS NOT NULL) OR "
            "(state IN ('queued','leased','retry_wait') AND terminal_at IS NULL)",
            name="ck_auth_email_outbox_terminal_timestamp_matches_state",
        ),
        sa.CheckConstraint("payload_format_version > 0", name="ck_auth_email_outbox_positive_payload_format_version"),
        sa.ForeignKeyConstraint(
            ["challenge_id"], ["auth_email_otp_challenges.id"],
            name="fk_auth_email_outbox_challenge_id_auth_email_otp_challenges", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_auth_email_outbox"),
        sa.UniqueConstraint("challenge_id", name="uq_auth_email_outbox_challenge_id"),
        sa.UniqueConstraint("provider_idempotency_key", name="uq_auth_email_outbox_provider_idempotency_key"),
    )
    op.create_index("ix_auth_email_outbox_state_next_attempt", "auth_email_outbox", ["state", "next_attempt_at"])
    op.create_index("ix_auth_email_outbox_state_lease_expiry", "auth_email_outbox", ["state", "lease_expires_at"])
    op.create_index("ix_auth_email_outbox_terminal_at", "auth_email_outbox", ["terminal_at"])

    op.create_table(
        "auth_email_otp_active_email_claims",
        sa.Column("key_id", sa.String(32), nullable=False),
        sa.Column("email_hmac", sa.String(64), nullable=False),
        sa.Column("challenge_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["challenge_id"], ["auth_email_otp_challenges.id"],
            name="fk_otp_claim_challenge", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("key_id", "email_hmac", name="pk_auth_email_otp_active_email_claims"),
        sa.UniqueConstraint("challenge_id", "key_id", name="uq_auth_email_otp_active_claim_challenge_key"),
    )
    op.create_index(
        "ix_auth_email_otp_active_email_claims_challenge_id",
        "auth_email_otp_active_email_claims",
        ["challenge_id"],
    )

    op.create_table(
        "auth_rate_limit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("event_group_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("scope", sa.String(24), nullable=False),
        sa.Column("identifier_key_id", sa.String(32), nullable=False),
        sa.Column("identifier_hmac", sa.String(64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "scope IN ('email_request','ip_request','ip_verify')",
            name="ck_auth_rate_limit_events_valid_scope",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_auth_rate_limit_events"),
        sa.UniqueConstraint(
            "event_group_id", "scope", "identifier_key_id",
            name="uq_auth_rate_limit_event_group_scope_key",
        ),
    )
    op.create_index(
        "ix_auth_rate_limit_events_scope_identifier_time",
        "auth_rate_limit_events",
        ["scope", "identifier_key_id", "identifier_hmac", "occurred_at"],
    )
    op.create_index("ix_auth_rate_limit_events_occurred_at", "auth_rate_limit_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_auth_rate_limit_events_occurred_at", table_name="auth_rate_limit_events")
    op.drop_index("ix_auth_rate_limit_events_scope_identifier_time", table_name="auth_rate_limit_events")
    op.drop_table("auth_rate_limit_events")

    op.drop_index(
        "ix_auth_email_otp_active_email_claims_challenge_id",
        table_name="auth_email_otp_active_email_claims",
    )
    op.drop_table("auth_email_otp_active_email_claims")

    op.drop_index("ix_auth_email_outbox_terminal_at", table_name="auth_email_outbox")
    op.drop_index("ix_auth_email_outbox_state_lease_expiry", table_name="auth_email_outbox")
    op.drop_index("ix_auth_email_outbox_state_next_attempt", table_name="auth_email_outbox")
    op.drop_table("auth_email_outbox")

    op.drop_index("ix_auth_email_otp_challenges_expires_at", table_name="auth_email_otp_challenges")
    op.drop_index("ix_auth_email_otp_challenges_email_created", table_name="auth_email_otp_challenges")
    op.drop_table("auth_email_otp_challenges")

    op.drop_index("ix_user_email_aliases_user_id", table_name="user_email_aliases")
    op.drop_table("user_email_aliases")

    op.drop_index("uq_consumers_user_id", table_name="consumers")
    op.drop_constraint("fk_consumers_user_id_users", "consumers", type_="foreignkey")
    op.drop_column("consumers", "user_id")
    op.drop_column("users", "email_hmac_key_id")
