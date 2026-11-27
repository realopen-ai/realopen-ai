"""Persist direct image generations and index their independent Lens sources."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "b4d19f287c60"
down_revision = "abc690ab4e21"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "image_generations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("parameters", JSONB(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("elapsed_seconds", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_image_generations_created_at", "image_generations", ["created_at"])
    op.add_column("lens_images", sa.Column("generation_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_lens_images_generation",
        "lens_images",
        "image_generations",
        ["generation_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint("uq_lens_images_generation", "lens_images", ["generation_id"])
    op.drop_constraint("lens_image_one_source", "lens_images", type_="check")
    op.create_check_constraint(
        "lens_image_one_source",
        "lens_images",
        "num_nonnulls(document_id, document_chunk_id, message_id, generation_id) = 1 AND ((message_id IS NULL AND output_index IS NULL) OR (message_id IS NOT NULL AND output_index IS NOT NULL AND output_index >= 0))",
    )


def downgrade():
    op.execute("DELETE FROM lens_images WHERE generation_id IS NOT NULL")
    op.drop_constraint("lens_image_one_source", "lens_images", type_="check")
    op.drop_constraint("uq_lens_images_generation", "lens_images", type_="unique")
    op.drop_constraint("fk_lens_images_generation", "lens_images", type_="foreignkey")
    op.drop_column("lens_images", "generation_id")
    op.create_check_constraint(
        "lens_image_one_source",
        "lens_images",
        "num_nonnulls(document_id, document_chunk_id, message_id) = 1 AND ((message_id IS NULL AND output_index IS NULL) OR (message_id IS NOT NULL AND output_index IS NOT NULL AND output_index >= 0))",
    )
    op.drop_index("ix_image_generations_created_at", table_name="image_generations")
    op.drop_table("image_generations")
