"""word stems of document_chunks, for ranked search by words

Revision ID: a4d7e1c9b3f6
Revises: e5c8f2d0a4b7
Create Date: 2026-12-25 21:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.services.retrieval.words import stems

revision: str = "a4d7e1c9b3f6"
down_revision: Union[str, Sequence[str], None] = "e5c8f2d0a4b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS search_words tsvector")
    connection = op.get_bind()
    last = "00000000-0000-0000-0000-000000000000"
    while True:
        rows = connection.execute(
            sa.text(
                "SELECT id, text FROM document_chunks WHERE id > CAST(:last AS uuid) "
                "ORDER BY id LIMIT 1000"
            ),
            {"last": last},
        ).all()
        if not rows:
            break
        connection.execute(
            sa.text(
                "UPDATE document_chunks SET search_words = to_tsvector('simple', :words) "
                "WHERE id = CAST(:id AS uuid)"
            ),
            [{"id": str(row.id), "words": " ".join(stems(row.text))} for row in rows],
        )
        last = str(rows[-1].id)
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_document_chunks_search_words_gin "
        "ON document_chunks USING gin (search_words)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_search_words_gin")
    op.execute("ALTER TABLE document_chunks DROP COLUMN IF EXISTS search_words")
