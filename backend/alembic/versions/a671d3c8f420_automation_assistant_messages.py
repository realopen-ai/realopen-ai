"""Track the assistant message owned by each running automation."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a671d3c8f420"
down_revision = "ad5e7a3db4c2"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "automation_runs", sa.Column("assistant_message_id", postgresql.UUID(as_uuid=True))
    )
    op.create_foreign_key(
        "fk_automation_runs_assistant_message",
        "automation_runs",
        "messages",
        ["assistant_message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade():
    op.drop_constraint(
        "fk_automation_runs_assistant_message", "automation_runs", type_="foreignkey"
    )
    op.drop_column("automation_runs", "assistant_message_id")
