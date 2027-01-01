"""Workspace model decisions and scoped, retained forecasts."""

import sqlalchemy as sa
from alembic import op

revision = "0008_predictions"
down_revision = "0007_knowledge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_decisions",
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created", sa.BigInteger(), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("active", sa.String(32), nullable=False),
        sa.UniqueConstraint("workspace_id", "id"),
        sa.CheckConstraint("revision BETWEEN 1 AND 256"),
        sa.CheckConstraint("action IN ('validate','promote','rollback')"),
    )
    op.create_table(
        "prediction_points",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), primary_key=True),
        sa.Column("service_id", sa.String(48), primary_key=True),
        sa.Column("at", sa.BigInteger(), primary_key=True),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("feedback", sa.String(16)),
        sa.CheckConstraint("feedback IN ('useful','false_alarm')"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["simulation_runs.workspace_id", "simulation_runs.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_prediction_batch", "prediction_points", ["workspace_id", "run_id", "at"])
    if op.get_context().dialect.name == "postgresql":
        for table in ("model_decisions", "prediction_points"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("prediction_points")
    op.drop_table("model_decisions")
