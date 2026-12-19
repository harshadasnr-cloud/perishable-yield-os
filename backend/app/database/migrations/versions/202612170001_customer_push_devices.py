"""Add opt-in Expo push device registrations.

Revision ID: 202612170001
Revises: 1c34a11c0001

Additive only. This migration has not been applied to any database.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "202612170001"
down_revision: Union[str, Sequence[str], None] = "1c34a11c0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "consumer_push_devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("consumer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expo_push_token", sa.String(length=512), nullable=False),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("platform IN ('android','ios')", name="consumer_push_devices_platform"),
        sa.ForeignKeyConstraint(["consumer_id"], ["consumers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("expo_push_token", name="uq_consumer_push_devices_token"),
    )
    op.create_index(
        "ix_consumer_push_devices_consumer_active",
        "consumer_push_devices",
        ["consumer_id", "is_active"],
    )


def downgrade() -> None:
    op.drop_index("ix_consumer_push_devices_consumer_active", table_name="consumer_push_devices")
    op.drop_table("consumer_push_devices")
