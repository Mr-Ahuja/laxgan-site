"""scheduled_runs: table for future-dated engine start scheduling

Revision ID: 0005_scheduled_runs
Revises: 0004_open_drive_trailing
Create Date: 2026-07-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_scheduled_runs"
down_revision: str | None = "0004_open_drive_trailing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scheduled_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("strategy", sa.String(128), nullable=False),
        sa.Column("instrument", sa.String(32), nullable=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("params_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("scheduled_date", sa.String(10), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("triggered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_scheduled_runs_date_status", "scheduled_runs", ["scheduled_date", "status"])


def downgrade() -> None:
    op.drop_index("ix_scheduled_runs_date_status", table_name="scheduled_runs")
    op.drop_table("scheduled_runs")
