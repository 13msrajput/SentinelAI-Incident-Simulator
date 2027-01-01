"""Workspace-owned service registry, bounded observations and simulation manifests."""

import sqlalchemy as sa
from alembic import op

revision = "0003_telemetry"
down_revision = "0002_identity"
branch_labels = None
depends_on = None


def workspace_key() -> sa.Column[str]:
    return sa.Column(
        "workspace_id",
        sa.String(36),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        primary_key=True,
    )


def upgrade() -> None:
    op.create_table(
        "telemetry_services",
        workspace_key(),
        sa.Column("environment_id", sa.String(16), primary_key=True),
        sa.Column("service_id", sa.String(32), primary_key=True),
        sa.CheckConstraint("environment_id IN ('commerce','application')"),
    )
    op.create_table(
        "simulation_runs",
        workspace_key(),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("pattern", sa.String(16), nullable=False),
        sa.Column("started", sa.BigInteger(), nullable=False),
        sa.Column("created_us", sa.BigInteger(), nullable=False),
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("last_tick", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("state IN ('running','paused','stopped')"),
    )
    op.create_index(
        "uq_simulation_active",
        "simulation_runs",
        ["workspace_id"],
        unique=True,
        sqlite_where=sa.text("state!='stopped'"),
        postgresql_where=sa.text("state!='stopped'"),
    )
    op.create_index(
        "ix_simulation_history", "simulation_runs", ["workspace_id", "created_us", "id"]
    )
    op.create_table(
        "telemetry_events",
        workspace_key(),
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36)),
        sa.Column("template", sa.String(512)),
        sa.Column("environment_id", sa.String(16), nullable=False),
        sa.Column("service_id", sa.String(32), nullable=False),
        sa.Column("occurred_us", sa.BigInteger(), nullable=False),
        sa.Column("received_at", sa.BigInteger(), nullable=False),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("trace_id", sa.String(32)),
        sa.Column("span_id", sa.String(16)),
        sa.Column("metric", sa.String(32)),
        sa.Column("value", sa.Float()),
        sa.Column("message", sa.String(512)),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.CheckConstraint(
            "(environment_id='commerce' AND run_id IS NOT NULL) OR "
            "(environment_id='application' AND run_id IS NULL)"
        ),
        sa.CheckConstraint("severity IN ('info','warning','error','critical')"),
        sa.CheckConstraint(
            "type IN ('metric','log','span','health','deployment','fault','incident')"
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["simulation_runs.workspace_id", "simulation_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "environment_id", "service_id"],
            [
                "telemetry_services.workspace_id",
                "telemetry_services.environment_id",
                "telemetry_services.service_id",
            ],
            ondelete="CASCADE",
        ),
    )
    for name, columns in {
        "time": ["workspace_id", "environment_id", "occurred_us", "event_id"],
        "service": ["workspace_id", "environment_id", "service_id", "occurred_us"],
        "trace": ["workspace_id", "environment_id", "trace_id", "span_id"],
        "expiry": ["occurred_us"],
        "run": ["workspace_id", "run_id", "occurred_us"],
    }.items():
        op.create_index("ix_telemetry_" + name, "telemetry_events", columns)
    op.create_index(
        "uq_telemetry_span",
        "telemetry_events",
        ["workspace_id", "environment_id", "trace_id", "span_id"],
        unique=True,
        sqlite_where=sa.text("type='span'"),
        postgresql_where=sa.text("type='span'"),
    )
    op.create_table(
        "simulation_faults",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("start_step", sa.Integer(), primary_key=True),
        sa.Column("scenario", sa.String(40), nullable=False),
        sa.Column("duration", sa.Integer(), nullable=False),
        sa.Column("end_step", sa.Integer()),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["simulation_runs.workspace_id", "simulation_runs.id"],
            ondelete="CASCADE",
        ),
    )
    if op.get_bind().dialect.name == "postgresql":
        for table in (
            "telemetry_services",
            "telemetry_events",
            "simulation_runs",
            "simulation_faults",
        ):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    for table in ("simulation_faults", "telemetry_events", "simulation_runs", "telemetry_services"):
        op.drop_table(table)
