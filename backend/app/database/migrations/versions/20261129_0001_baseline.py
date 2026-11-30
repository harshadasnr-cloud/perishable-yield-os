"""Initial baseline migration placeholder (no business tables yet).

Revision ID: 0001_baseline
Revises:
Create Date: 2026-11-29 23:55:00
"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = "0001_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Baseline revision before domain models are introduced."""
    pass


def downgrade() -> None:
    """Revert baseline revision."""
    pass
