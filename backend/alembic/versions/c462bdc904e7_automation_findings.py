"""Remember verified findings and durable new-finding alerts per automation."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c462bdc904e7"
down_revision = "a671d3c8f420"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("automations", "automation_runs"):
        op.add_column(
            table,
            sa.Column(
                "notify_new_findings", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
        )
    op.add_column("automation_runs", sa.Column("new_findings_count", sa.Integer()))
    op.create_table(
        "automation_findings",
        sa.Column("automation_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("url_key", sa.String(64), primary_key=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["automation_id"], ["automations.id"], ondelete="CASCADE"),
    )


def downgrade():
    op.drop_table("automation_findings")
    op.drop_column("automation_runs", "new_findings_count")
    for table in ("automation_runs", "automations"):
        op.drop_column(table, "notify_new_findings")
