"""Persist scoped incident projections and append-only revision history."""

import sqlalchemy as sa
from alembic import op

revision = "0006_incidents"
down_revision = "0005_investigation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "incidents",
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("environment_id", sa.String(16), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("reference", sa.String(24), nullable=False),
        sa.Column("source_key", sa.String(100), nullable=False),
        sa.Column("run_id", sa.String(36)),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("description", sa.String(512), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("owner", sa.String(36)),
        sa.Column("services", sa.Text(), nullable=False),
        sa.Column("tags", sa.Text(), nullable=False),
        sa.Column("created", sa.BigInteger(), nullable=False),
        sa.Column("detected", sa.BigInteger()),
        sa.Column("acknowledged", sa.BigInteger()),
        sa.Column("resolved", sa.BigInteger()),
        sa.Column("closed", sa.BigInteger()),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.CheckConstraint("revision >= 1"),
        sa.CheckConstraint("environment_id IN ('commerce','application')"),
        sa.CheckConstraint(
            "status IN ('detected','acknowledged','investigating','mitigating','resolved','closed')"
        ),
        sa.CheckConstraint("severity IN ('low','medium','high','critical')"),
        sa.UniqueConstraint("workspace_id", "environment_id", "source_key"),
        sa.UniqueConstraint("workspace_id", "reference"),
    )
    op.create_index(
        "ix_incident_queue", "incidents", ["workspace_id", "environment_id", "created", "id"]
    )
    op.create_index("ix_incident_expiry", "incidents", ["created"])
    op.create_table(
        "incident_events",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("environment_id", sa.String(16), primary_key=True),
        sa.Column("incident_id", sa.String(36), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("actor", sa.String(36), nullable=False),
        sa.Column("recorded", sa.BigInteger(), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "environment_id", "incident_id"],
            ["incidents.workspace_id", "incidents.environment_id", "incidents.id"],
            ondelete="CASCADE",
        ),
    )
    if op.get_context().dialect.name == "postgresql":
        for table in ("incidents", "incident_events"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("incident_events")
    op.drop_table("incidents")
