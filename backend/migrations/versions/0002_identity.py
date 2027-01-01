"""Add private identity, workspace membership, invitations, guest admission and security audit."""

import sqlalchemy as sa
from alembic import op

revision = "0002_identity"
down_revision = "0001_native"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("issuer", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(36), nullable=False),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.UniqueConstraint("issuer", "subject"),
    )
    op.create_table(
        "identity_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id"), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_sessions_expiry", "identity_sessions", ["expires_at"])
    op.create_table(
        "workspaces",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("guest_digest", sa.String(64), unique=True),
        sa.Column("expires_at", sa.BigInteger()),
        sa.CheckConstraint(
            "(kind='private' AND guest_digest IS NULL AND expires_at IS NULL) OR "
            "(kind='demo' AND guest_digest IS NOT NULL AND expires_at IS NOT NULL)"
        ),
    )
    op.create_index("ix_workspaces_expiry", "workspaces", ["kind", "expires_at"])
    op.create_table(
        "memberships",
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("profiles.id"), primary_key=True),
        sa.Column("role", sa.String(16), nullable=False),
        sa.CheckConstraint("role IN ('owner','administrator','engineer','viewer')"),
    )
    op.create_index("ix_members_profile", "memberships", ["profile_id", "workspace_id"])
    op.create_table(
        "invitations",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("issued_by", sa.String(36), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("expires_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("role IN ('administrator','engineer','viewer')"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "issued_by"],
            ["memberships.workspace_id", "memberships.profile_id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_invitations_workspace", "invitations", ["workspace_id", "expires_at"])
    op.create_table(
        "security_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("occurred_at", sa.BigInteger(), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column(
            "workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE")
        ),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("profiles.id")),
        sa.Column("target_id", sa.String(36)),
        sa.Column("action", sa.String(48), nullable=False),
    )
    op.create_index("ix_audit_time", "security_events", ["occurred_at"])
    op.create_index("ix_audit_scope", "security_events", ["workspace_id", "occurred_at", "id"])
    if op.get_bind().dialect.name == "sqlite":
        op.execute(
            "CREATE TRIGGER security_events_immutable BEFORE UPDATE ON security_events "
            "BEGIN SELECT RAISE(ABORT, 'immutable security event'); END"
        )
    elif op.get_bind().dialect.name == "postgresql":
        # Deny direct access through hosted browser roles, including default table grants.
        for table in (
            "profiles",
            "identity_sessions",
            "workspaces",
            "memberships",
            "invitations",
            "security_events",
        ):
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    for table in (
        "security_events",
        "invitations",
        "memberships",
        "workspaces",
        "identity_sessions",
        "profiles",
    ):
        op.drop_table(table)
