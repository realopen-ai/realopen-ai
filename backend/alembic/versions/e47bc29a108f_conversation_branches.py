"""Link existing transcripts and preserve edited prompt branches."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "e47bc29a108f"
down_revision = "d39a821c705e"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("conversations", sa.Column("active_leaf_message_id", postgresql.UUID(as_uuid=True), nullable=True))
    for name in ("parent_message_id", "branch_leaf_message_id", "attachment_source_message_id"):
        op.add_column("messages", sa.Column(name, postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("fk_messages_parent", "messages", "messages", ["parent_message_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_messages_parent_message_id", "messages", ["parent_message_id"])
    op.execute("""
        WITH ordered AS (
            SELECT id, lag(id) OVER (PARTITION BY conversation_id ORDER BY created_at, id) AS parent
            FROM messages
        ) UPDATE messages m SET parent_message_id = ordered.parent FROM ordered WHERE m.id = ordered.id
    """)
    op.execute("""
        UPDATE conversations c SET active_leaf_message_id = latest.id
        FROM (SELECT DISTINCT ON (conversation_id) conversation_id, id FROM messages
              ORDER BY conversation_id, created_at DESC, id DESC) latest
        WHERE c.id = latest.conversation_id
    """)
    op.execute("""
        UPDATE messages m SET branch_leaf_message_id = c.active_leaf_message_id
        FROM conversations c WHERE m.conversation_id = c.id AND m.role = 'user'
    """)


def downgrade():
    op.drop_index("ix_messages_parent_message_id", table_name="messages")
    op.drop_constraint("fk_messages_parent", "messages", type_="foreignkey")
    for name in ("attachment_source_message_id", "branch_leaf_message_id", "parent_message_id"):
        op.drop_column("messages", name)
    op.drop_column("conversations", "active_leaf_message_id")
