"""Index the stable Studio history pagination order."""

from alembic import op

revision = "c2a8490df671"
down_revision = "b4d19f287c60"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_image_generations_created_at_id", "image_generations", ["created_at", "id"])


def downgrade():
    op.drop_index("ix_image_generations_created_at_id", table_name="image_generations")
