"""add the new built-in presentation templates and refresh the old ones

Revision ID: c1d8e5f2a7b4
Revises: c462bdc904e7
Create Date: 2026-12-22

"""

import json

import sqlalchemy as sa
from alembic import op

revision = "c1d8e5f2a7b4"
down_revision = "c462bdc904e7"
branch_labels = None
depends_on = None

# (slug, old description, new description, tags)
CHANGED = [
    (
        "corporate",
        "Navy blue professional theme",
        "Clean white slides with a navy cover and blue accents",
        ["business", "professional", "light"],
    ),
    (
        "modern",
        "Teal and orange vibrant theme",
        "Bold geometric cover in deep green and coral",
        ["geometric", "bold", "light"],
    ),
    (
        "elegant",
        "Dark purple and gold sophisticated theme",
        "Ivory slides with serif titles, aubergine and gold",
        ["serif", "formal", "light"],
    ),
]
ADDED = [
    (
        "editorial",
        "Editorial",
        "Magazine style: black serif titles, white space and red",
        ["serif", "minimal", "light"],
    ),
    (
        "midnight",
        "Midnight",
        "Dark slides with mint accents, for tech and product talks",
        ["tech", "product", "dark"],
    ),
    (
        "terracotta",
        "Terracotta",
        "Warm cream slides with olive, clay and rounded arches",
        ["warm", "friendly", "light"],
    ),
]


def upgrade() -> None:
    # An empty table is filled at startup. Templates the user edited keep
    # their details, and startup draws the previews cleared here.
    for slug, old, new, tags in CHANGED:
        op.execute(
            sa.text(
                "UPDATE templates SET description = :new, tags = CAST(:tags AS jsonb), "
                "thumbnail = NULL WHERE slug = :slug AND description = :old "
                "AND updated_at - created_at < interval '1 second'"
            ).bindparams(new=new, tags=json.dumps(tags), slug=slug, old=old)
        )
    for slug, name, description, tags in ADDED:
        op.execute(
            sa.text(
                "INSERT INTO templates (id, display_name, slug, description, tags, "
                "path, created_at, updated_at) "
                "SELECT gen_random_uuid(), :name, :slug, :description, "
                "CAST(:tags AS jsonb), :path, now(), now() "
                "WHERE EXISTS (SELECT 1 FROM templates) "
                "AND NOT EXISTS (SELECT 1 FROM templates WHERE slug = :slug)"
            ).bindparams(
                name=name,
                slug=slug,
                description=description,
                tags=json.dumps(tags),
                path=f"{slug}.pptx",
            )
        )


def downgrade() -> None:
    # The rows may have been edited or used since, so they are kept.
    pass
