"""open_drive_trailing: strategy_events table, extended runs/trades columns

Revision ID: 0004_open_drive_trailing
Revises: 0003_instruments
Create Date: 2026-07-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_open_drive_trailing"
down_revision: str | None = "0003_instruments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ── Extend runs ───────────────────────────────────────────────────────────
    op.add_column("runs", sa.Column("instrument", sa.String(32), nullable=True))
    op.add_column("runs", sa.Column("session_date", sa.String(10), nullable=True))

    # ── Extend trades ─────────────────────────────────────────────────────────
    op.add_column("trades", sa.Column("direction", sa.String(8), nullable=True))
    op.add_column("trades", sa.Column("opening_reference", sa.Float(), nullable=True))
    op.add_column("trades", sa.Column("opening_reference_source", sa.String(24), nullable=True))
    op.add_column("trades", sa.Column("best_favourable_pct", sa.Float(), nullable=True))
    op.add_column("trades", sa.Column("highest_milestone_pct", sa.Float(), nullable=True))
    op.add_column("trades", sa.Column("protected_move_pct_at_exit", sa.Float(), nullable=True))
    op.add_column("trades", sa.Column("entry_deviation_pct", sa.Float(), nullable=True))

    # ── New strategy_events table ─────────────────────────────────────────────
    op.create_table(
        "strategy_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=True),
        sa.Column("trade_id", sa.Integer(), nullable=True),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(48), nullable=False),
        sa.Column("phase", sa.String(32), nullable=True),
        sa.Column("exchange_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ltp", sa.Float(), nullable=True),
        sa.Column("payload_json", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_strategy_events_run_ts", "strategy_events", ["run_id", "ts"])
    op.create_index("ix_strategy_events_trade_ts", "strategy_events", ["trade_id", "ts"])
    op.create_index("ix_strategy_events_type_ts", "strategy_events", ["event_type", "ts"])


def downgrade() -> None:
    op.drop_index("ix_strategy_events_type_ts", table_name="strategy_events")
    op.drop_index("ix_strategy_events_trade_ts", table_name="strategy_events")
    op.drop_index("ix_strategy_events_run_ts", table_name="strategy_events")
    op.drop_table("strategy_events")

    op.drop_column("trades", "entry_deviation_pct")
    op.drop_column("trades", "protected_move_pct_at_exit")
    op.drop_column("trades", "highest_milestone_pct")
    op.drop_column("trades", "best_favourable_pct")
    op.drop_column("trades", "opening_reference_source")
    op.drop_column("trades", "opening_reference")
    op.drop_column("trades", "direction")

    op.drop_column("runs", "session_date")
    op.drop_column("runs", "instrument")
