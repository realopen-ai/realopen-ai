"""index the document pieces that flashcards and notes come from

Deleting a document read every flashcard and note once for each of its pieces.

Revision ID: e5c8f2d0a4b7
Revises: d4b7e1c9f3a6
Create Date: 2026-12-25

"""

from alembic import op

revision = "e5c8f2d0a4b7"
down_revision = "d4b7e1c9f3a6"
branch_labels = None
depends_on = None

TABLES = ("flashcards", "study_notes")


def upgrade() -> None:
    for table in TABLES:
        op.create_index(
            f"ix_{table}_source_chunk_id", table, ["source_chunk_id"], if_not_exists=True
        )


def downgrade() -> None:
    for table in TABLES:
        op.drop_index(f"ix_{table}_source_chunk_id", table_name=table, if_exists=True)
