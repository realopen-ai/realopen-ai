"""Preserve regenerated assistant responses and the selected version."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d39a821c705e"
down_revision = "c2a8490df671"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("messages", sa.Column("response_versions", postgresql.JSONB(), nullable=True))
    op.add_column("messages", sa.Column("response_version_index", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("messages", "response_version_index")
    op.drop_column("messages", "response_versions")
