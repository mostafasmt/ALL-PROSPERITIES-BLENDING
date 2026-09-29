"""Global material catalog and its property-value index.

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "catalog_materials",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("phase", sa.String(16), nullable=False),
        sa.Column("product_type", sa.String(64), nullable=True),
        sa.Column("family", sa.String(64), nullable=True),
        sa.Column("origin", sa.String(16), nullable=False),
        sa.Column("pack", sa.String(128), nullable=False),
        sa.Column("cas", sa.String(16), nullable=True),
        sa.Column("formula", sa.String(64), nullable=True),
        sa.Column("template", sa.Boolean(), nullable=False),
        sa.Column("read_only", sa.Boolean(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("sections", sa.JSON(), nullable=False),
        sa.Column("search_text", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("completeness", sa.JSON(), nullable=False),
        sa.Column("completeness_score", sa.Float(), nullable=False),
        sa.Column("ready", sa.Boolean(), nullable=False),
        sa.Column("property_count", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_at", TZ, nullable=False),
        sa.Column("updated_at", TZ, nullable=False),
    )
    for col in ("name", "category", "phase", "product_type", "family", "origin", "cas", "formula",
                "completeness_score", "ready"):
        op.create_index(f"ix_catalog_materials_{col}", "catalog_materials", [col])
    op.create_table(
        "catalog_property_index",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("material_id", sa.String(128), sa.ForeignKey("catalog_materials.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("property_id", sa.String(64), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("quality", sa.String(16), nullable=False),
        sa.Column("confidence", sa.String(12), nullable=False),
    )
    op.create_index("ix_catalog_property_index_material_id", "catalog_property_index", ["material_id"])
    op.create_index("ix_catalog_prop_value", "catalog_property_index", ["property_id", "value"])


def downgrade() -> None:
    op.drop_table("catalog_property_index")
    op.drop_table("catalog_materials")
