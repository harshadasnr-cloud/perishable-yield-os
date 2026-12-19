"""rename Phase 1B CHECK constraints to canonical ORM names

Revision ID: 1b01c0ffee02
Revises: 1b01c0ffee01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "1b01c0ffee02"
down_revision: Union[str, Sequence[str], None] = "1b01c0ffee01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Each operation renames an existing CHECK in place. PostgreSQL retains the
# original parsed CHECK expression; no constraint is dropped or recreated.
_RENAMES = (
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_auth_email_otp_challeng_203e",
        "ck_auth_email_otp_challenges_superseded_timestamp_matches_state",
    ),
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_auth_email_otp_challeng_2bfc",
        "ck_auth_email_otp_challenges_valid_state",
    ),
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_auth_email_otp_challeng_566a",
        "ck_auth_email_otp_challenges_expired_timestamp_matches_state",
    ),
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_auth_email_otp_challeng_57d1",
        "ck_auth_email_otp_challenges_valid_failed_attempts",
    ),
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_auth_email_otp_challeng_6241",
        "ck_auth_email_otp_challenges_activation_timestamp_matches_state",
    ),
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_auth_email_otp_challeng_cbf3",
        "ck_auth_email_otp_challenges_valid_expiry",
    ),
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_auth_email_otp_challeng_f308",
        "ck_auth_email_otp_challenges_consumed_timestamp_matches_state",
    ),
    (
        "auth_email_otp_challenges",
        "ck_auth_email_otp_challenges_ck_otp_ch_delivery_failed_at",
        "ck_otp_ch_delivery_failed_at",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_lease_fields_match",
        "ck_auth_email_outbox_lease_fields_match",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_lease_matches_state",
        "ck_auth_email_outbox_lease_matches_state",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_nonnegative_a_ad41",
        "ck_auth_email_outbox_nonnegative_attempt_count",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_nonnegative_l_bb43",
        "ck_auth_email_outbox_nonnegative_lease_generation",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_payload_matches_state",
        "ck_auth_email_outbox_payload_matches_state",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_positive_payl_571b",
        "ck_auth_email_outbox_positive_payload_format_version",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_terminal_time_f829",
        "ck_auth_email_outbox_terminal_timestamp_matches_state",
    ),
    (
        "auth_email_outbox",
        "ck_auth_email_outbox_ck_auth_email_outbox_valid_state",
        "ck_auth_email_outbox_valid_state",
    ),
)


def _rename_constraint(table_name: str, old_name: str, new_name: str) -> None:
    # Identifiers are fixed, reviewed migration constants (not user input).
    op.execute(
        sa.text(
            f'ALTER TABLE "{table_name}" '
            f'RENAME CONSTRAINT "{old_name}" TO "{new_name}"'
        )
    )


def upgrade() -> None:
    for table_name, old_name, new_name in _RENAMES:
        _rename_constraint(table_name, old_name, new_name)


def downgrade() -> None:
    for table_name, old_name, new_name in reversed(_RENAMES):
        _rename_constraint(table_name, new_name, old_name)
