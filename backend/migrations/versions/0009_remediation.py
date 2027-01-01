"""Incident-scoped proposals, conditional state and immutable execution receipts."""

import sqlalchemy as sa
from alembic import op

revision = "0009_remediation"
down_revision = "0008_predictions"
branch_labels = None
depends_on = None

STATES = (
    "('proposed','awaiting_approval','approved','rejected','cancelled','expired',"
    "'executing','verifying','succeeded','failed')"
)


def upgrade() -> None:
    op.create_table(
        "remediations",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("environment_id", sa.String(16), nullable=False),
        sa.Column("incident_id", sa.String(36), nullable=False),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("created_us", sa.BigInteger(), nullable=False),
        sa.Column("proposal", sa.Text(), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("expires", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("environment_id='commerce'"),
        sa.CheckConstraint("revision BETWEEN 0 AND 10"),
        sa.CheckConstraint("state IN " + STATES),
        sa.ForeignKeyConstraint(
            ["workspace_id", "environment_id", "incident_id"],
            ["incidents.workspace_id", "incidents.environment_id", "incidents.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_remediation_incident", "remediations", ["workspace_id", "incident_id", "created_us"]
    )
    active = sa.text("state IN ('proposed','awaiting_approval','approved','executing','verifying')")
    op.create_index(
        "ux_remediation_run",
        "remediations",
        ["workspace_id", "run_id"],
        unique=True,
        sqlite_where=active,
        postgresql_where=active,
    )
    op.create_table(
        "remediation_events",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("proposal_id", sa.String(36), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("state", sa.String(24), nullable=False),
        sa.Column("actor", sa.String(36), nullable=False),
        sa.Column("recorded_us", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(512), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("request_key", sa.String(36)),
        sa.Column("fingerprint", sa.String(64)),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("facts", sa.Text(), nullable=False),
        sa.UniqueConstraint("workspace_id", "request_key"),
        sa.UniqueConstraint("workspace_id", "proposal_id", "state"),
        sa.CheckConstraint("state IN " + STATES),
        sa.ForeignKeyConstraint(
            ["workspace_id", "proposal_id"],
            ["remediations.workspace_id", "remediations.id"],
            ondelete="CASCADE",
        ),
    )
    if op.get_context().dialect.name == "postgresql":
        for table in ("remediations", "remediation_events"):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("remediation_events")
    op.drop_table("remediations")
