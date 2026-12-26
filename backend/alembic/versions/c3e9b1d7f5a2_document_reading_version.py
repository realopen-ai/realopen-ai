"""which version of the reading a document was indexed with

Revision ID: c3e9b1d7f5a2
Revises: b7f2a9d4c8e1
Create Date: 2026-12-26 04:00:00.000000

"""

from typing import Sequence, Union

from alembic import op

revision: str = "c3e9b1d7f5a2"
down_revision: Union[str, Sequence[str], None] = "b7f2a9d4c8e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS reading_version integer")


def downgrade() -> None:
    op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS reading_version")
