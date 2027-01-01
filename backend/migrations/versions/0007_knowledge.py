"""Workspace runbook revisions and incident-bound investigation records."""

import sqlalchemy as sa
from alembic import op

revision = "0007_knowledge"
down_revision = "0006_incidents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "runbook_versions",
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
        sa.Column("service", sa.String(48), nullable=False),
        sa.Column("created", sa.BigInteger(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("passages", sa.Text(), nullable=False),
        sa.CheckConstraint("version BETWEEN 1 AND 16"),
    )
    op.create_index(
        "ix_runbook_current", "runbook_versions", ["workspace_id", "current", "archived", "service"]
    )
    op.create_index(
        "ux_runbook_head",
        "runbook_versions",
        ["workspace_id", "id"],
        unique=True,
        sqlite_where=sa.text("current"),
        postgresql_where=sa.text("current"),
    )
    op.create_table(
        "investigation_reports",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("environment_id", sa.String(16), primary_key=True),
        sa.Column("incident_id", sa.String(36), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created", sa.BigInteger(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.Integer()),
        sa.Column("requested", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("report", sa.Text()),
        sa.ForeignKeyConstraint(
            ["workspace_id", "environment_id", "incident_id"],
            ["incidents.workspace_id", "incidents.environment_id", "incidents.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("state IN ('prepared','generating','complete','cancelled','expired')"),
    )
    op.create_index(
        "ux_investigation_active",
        "investigation_reports",
        ["workspace_id"],
        unique=True,
        sqlite_where=sa.text("state IN ('prepared','generating')"),
        postgresql_where=sa.text("state IN ('prepared','generating')"),
    )
    if op.get_context().dialect.name == "postgresql":
        for table in ("runbook_versions", "investigation_reports"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("investigation_reports")
    op.drop_table("runbook_versions")
