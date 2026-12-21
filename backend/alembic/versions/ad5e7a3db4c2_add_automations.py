"""Persist automation schedules and their run queue."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "ad5e7a3db4c2"
down_revision = "b75cf3f9021a"
branch_labels = None
depends_on = None


def upgrade():
    uuid = postgresql.UUID(as_uuid=True)
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "automations",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("frequency", sa.String(8), nullable=False),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("timezone", sa.String(128), nullable=False),
        sa.Column("next_run_at", timestamp),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("project_id", uuid),
        sa.Column("created_at", timestamp, nullable=False),
    )
    op.create_index("ix_automations_next_run_at", "automations", ["next_run_at"])
    op.create_table(
        "automation_runs",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("automation_id", uuid, nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("project_id", uuid),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("scheduled_for", timestamp),
        sa.Column("queued_at", timestamp, nullable=False),
        sa.Column("started_at", timestamp),
        sa.Column("finished_at", timestamp),
        sa.Column("conversation_id", uuid),
        sa.Column("error", sa.String(80)),
        sa.ForeignKeyConstraint(["automation_id"], ["automations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("automation_id", "scheduled_for", name="uq_automation_runs_occurrence"),
    )
    op.create_index("ix_automation_runs_automation_id", "automation_runs", ["automation_id"])
    op.create_index("ix_automation_runs_status_queue", "automation_runs", ["status", "queued_at"])


def downgrade():
    op.drop_table("automation_runs")
    op.drop_table("automations")
