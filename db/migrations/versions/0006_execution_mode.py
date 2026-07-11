"""scheduled_runs: add execution_mode column

Revision ID: 0006_execution_mode
Revises: 0005_scheduled_runs
Create Date: 2026-07-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_execution_mode"
down_revision: str | None = "0005_scheduled_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "scheduled_runs",
        sa.Column(
            "execution_mode",
            sa.String(16),
            nullable=False,
            server_default="tick",
        ),
    )


def downgrade() -> None:
    op.drop_column("scheduled_runs", "execution_mode")
