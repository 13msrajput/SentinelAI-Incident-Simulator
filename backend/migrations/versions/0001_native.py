"""Establish the native schema revision before domain tables arrive in M2."""

revision = "0001_native"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Alembic creates and stamps its version table in this transaction."""


def downgrade() -> None:
    """Return to the unversioned baseline."""
