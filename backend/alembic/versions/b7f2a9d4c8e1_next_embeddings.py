"""room for the vectors of another embedding model

Revision ID: b7f2a9d4c8e1
Revises: a4d7e1c9b3f6
Create Date: 2026-12-25 21:30:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "b7f2a9d4c8e1"
down_revision: Union[str, Sequence[str], None] = "a4d7e1c9b3f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = {
    "document_chunks": "embedding_next",
    "memories": "embedding_next",
    "conversations": "summary_embedding_next",
}


def upgrade() -> None:
    for table, column in COLUMNS.items():
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} vector(768)")


def downgrade() -> None:
    for table, column in COLUMNS.items():
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}")
