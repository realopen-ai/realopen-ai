"""index messages by conversation

Opening a chat read every message of every chat.

Revision ID: d4b7e1c9f3a6
Revises: c1d8e5f2a7b4
Create Date: 2026-12-25

"""

from alembic import op

revision = "d4b7e1c9f3a6"
down_revision = "c1d8e5f2a7b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_messages_conversation_id", "messages", ["conversation_id"], if_not_exists=True
    )


def downgrade() -> None:
    op.drop_index("ix_messages_conversation_id", table_name="messages", if_exists=True)
