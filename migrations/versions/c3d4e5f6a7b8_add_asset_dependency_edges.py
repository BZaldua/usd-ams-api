"""add_asset_dependency_edges

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-24 10:05:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create asset_dependency_edges table with boolean resolution flag and composite index."""
    op.create_table(
        "asset_dependency_edges",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("source_asset_id", sa.Integer(), nullable=False),
        sa.Column("source_master_version", sa.Integer(), nullable=True),
        sa.Column("source_version_id", sa.Integer(), nullable=True),
        sa.Column("source_storage_key", sa.String(length=512), nullable=False),
        sa.Column("target_asset_id", sa.Integer(), nullable=True),
        sa.Column("target_storage_key", sa.String(length=512), nullable=True),
        sa.Column("authored_path", sa.String(length=512), nullable=False),
        sa.Column("arc_type", sa.String(length=32), nullable=False),
        sa.Column("prim_path", sa.String(length=512), nullable=True),
        sa.Column(
            "is_resolved",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_asset_id"],
            ["assets.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_version_id"],
            ["versions.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["target_asset_id"],
            ["assets.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_storage_key",
            "authored_path",
            "arc_type",
            "prim_path",
            name="uq_source_dependency_edge",
        ),
    )
    op.create_index(
        op.f("ix_asset_dependency_edges_source_asset_id"),
        "asset_dependency_edges",
        ["source_asset_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_asset_dependency_edges_source_master_version"),
        "asset_dependency_edges",
        ["source_master_version"],
        unique=False,
    )
    op.create_index(
        op.f("ix_asset_dependency_edges_source_version_id"),
        "asset_dependency_edges",
        ["source_version_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_asset_dependency_edges_target_asset_id"),
        "asset_dependency_edges",
        ["target_asset_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_asset_dependency_edges_target_storage_key"),
        "asset_dependency_edges",
        ["target_storage_key"],
        unique=False,
    )
    op.create_index(
        "ix_asset_dependency_edges_target_source",
        "asset_dependency_edges",
        ["target_asset_id", "source_asset_id"],
        unique=False,
    )


def downgrade() -> None:
    """Drop asset_dependency_edges table and its indexes."""
    op.drop_index(
        "ix_asset_dependency_edges_target_source",
        table_name="asset_dependency_edges",
    )
    op.drop_index(
        op.f("ix_asset_dependency_edges_target_storage_key"),
        table_name="asset_dependency_edges",
    )
    op.drop_index(
        op.f("ix_asset_dependency_edges_target_asset_id"),
        table_name="asset_dependency_edges",
    )
    op.drop_index(
        op.f("ix_asset_dependency_edges_source_version_id"),
        table_name="asset_dependency_edges",
    )
    op.drop_index(
        op.f("ix_asset_dependency_edges_source_master_version"),
        table_name="asset_dependency_edges",
    )
    op.drop_index(
        op.f("ix_asset_dependency_edges_source_asset_id"),
        table_name="asset_dependency_edges",
    )
    op.drop_table("asset_dependency_edges")
