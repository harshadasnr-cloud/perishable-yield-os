"""rename rate-limit scope CHECK to its canonical ORM name

Revision ID: 1b01c0ffee03
Revises: 1b01c0ffee02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "1b01c0ffee03"
down_revision: Union[str, Sequence[str], None] = "1b01c0ffee02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_OLD_NAME = "ck_auth_rate_limit_events_ck_auth_rate_limit_events_valid_scope"
_CANONICAL_NAME = "ck_auth_rate_limit_events_valid_scope"


def upgrade() -> None:
    op.execute(
        sa.text(
            'ALTER TABLE "auth_rate_limit_events" '
            f'RENAME CONSTRAINT "{_OLD_NAME}" TO "{_CANONICAL_NAME}"'
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            'ALTER TABLE "auth_rate_limit_events" '
            f'RENAME CONSTRAINT "{_CANONICAL_NAME}" TO "{_OLD_NAME}"'
        )
    )
