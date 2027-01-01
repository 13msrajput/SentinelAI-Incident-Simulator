"""Bounded commerce predictions and symptom groups."""

import sqlalchemy as sa
from alembic import op

revision = "0004_detection"
down_revision = "0003_telemetry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "detection_groups",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("opened", sa.BigInteger(), primary_key=True),
        sa.Column("last_hit", sa.BigInteger(), nullable=False),
        sa.Column("recovered", sa.BigInteger()),
        sa.Column("feedback", sa.String(16)),
        sa.CheckConstraint("feedback IN ('useful','false_alarm')"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["simulation_runs.workspace_id", "simulation_runs.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_table(
        "detection_points",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("service_id", sa.String(32), nullable=False),
        sa.Column("at", sa.BigInteger(), nullable=False),
        sa.Column("group_opened", sa.BigInteger()),
        sa.Column("document", sa.Text(), nullable=False),
        sa.UniqueConstraint("workspace_id", "run_id", "service_id", "at"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "event_id"],
            ["telemetry_events.workspace_id", "telemetry_events.event_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["simulation_runs.workspace_id", "simulation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id", "group_opened"],
            ["detection_groups.workspace_id", "detection_groups.run_id", "detection_groups.opened"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_detection_group_points",
        "detection_points",
        ["workspace_id", "run_id", "group_opened", "service_id"],
    )
    if op.get_bind().dialect.name == "postgresql":
        for table in ("detection_groups", "detection_points"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("detection_points")
    op.drop_table("detection_groups")
