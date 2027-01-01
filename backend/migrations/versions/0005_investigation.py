"""Index retained trace timing and relationships for scoped investigation queries."""

import sqlalchemy as sa
from alembic import op

revision = "0005_investigation"
down_revision = "0004_detection"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for column in (
        sa.Column("span_parent", sa.String(16)),
        sa.Column("span_us", sa.BigInteger()),
        sa.Column("span_status", sa.String(5)),
    ):
        op.add_column("telemetry_events", column)
    if op.get_context().dialect.name == "postgresql":
        field = "document::jsonb->'payload'->>'{}'"
    else:
        field = "json_extract(document,'$.payload.{}')"
    duration = field.format("duration_ms")
    op.execute(
        "UPDATE telemetry_events SET span_parent="
        + field.format("parent_span_id")
        + ",span_status="
        + field.format("status")
        + f",span_us=CAST(ROUND(CAST({duration} AS NUMERIC)*1000) AS BIGINT) WHERE type='span'"
    )
    op.create_index(
        "ix_investigation_window",
        "telemetry_events",
        ["workspace_id", "environment_id", "type", "occurred_us", "trace_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_investigation_window", table_name="telemetry_events")
    for column in ("span_status", "span_us", "span_parent"):
        op.drop_column("telemetry_events", column)
