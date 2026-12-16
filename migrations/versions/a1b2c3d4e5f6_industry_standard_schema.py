"""industry_standard_schema

Revision ID: a1b2c3d4e5f6
Revises: 64919924304d
Create Date: 2026-12-08 13:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "64919924304d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema to animation pipeline standards."""
    op.create_index("ix_departments_asset_id", "departments", ["asset_id"], unique=False)
    op.create_index("ix_versions_department_id", "versions", ["department_id"], unique=False)

    op.add_column(
        "versions",
        sa.Column("meters_per_unit", sa.Float(), nullable=False, server_default="1.0"),
    )
    op.add_column(
        "versions",
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "versions",
        sa.Column("review_status", sa.String(length=32), nullable=False, server_default="Pending"),
    )
    op.execute(
        """
        UPDATE versions
        SET review_status = reviews.status
        FROM reviews
        WHERE reviews.version_id = versions.id
        """
    )

    op.alter_column(
        "reviews",
        "status",
        existing_type=sa.String(length=15),
        type_=sa.String(length=32),
        existing_nullable=False,
    )
    op.add_column(
        "reviews",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.drop_constraint("reviews_version_id_key", "reviews", type_="unique")
    op.create_index("ix_reviews_version_id", "reviews", ["version_id"], unique=False)

    op.create_table(
        "asset_dependencies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("relative_path", sa.String(length=512), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["version_id"], ["versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_key"),
        sa.UniqueConstraint("version_id", "relative_path", name="uq_version_dependency_path"),
    )
    op.create_index(
        "ix_asset_dependencies_version_id",
        "asset_dependencies",
        ["version_id"],
        unique=False,
    )

    op.create_table(
        "master_assemblies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), nullable=False),
        sa.Column("component_versions", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("storage_key"),
        sa.UniqueConstraint("asset_id", "version_number", name="uq_asset_master_version"),
    )
    op.create_index(
        "ix_master_assemblies_asset_id",
        "master_assemblies",
        ["asset_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_master_assemblies_asset_id", table_name="master_assemblies")
    op.drop_table("master_assemblies")
    op.drop_index("ix_asset_dependencies_version_id", table_name="asset_dependencies")
    op.drop_table("asset_dependencies")

    op.drop_index("ix_reviews_version_id", table_name="reviews")
    op.create_unique_constraint("reviews_version_id_key", "reviews", ["version_id"])
    op.drop_column("reviews", "created_at")
    op.alter_column(
        "reviews",
        "status",
        existing_type=sa.String(length=32),
        type_=sa.String(length=15),
        existing_nullable=False,
    )

    op.drop_column("versions", "review_status")
    op.drop_column("versions", "checksum_sha256")
    op.drop_column("versions", "meters_per_unit")

    op.drop_index("ix_versions_department_id", table_name="versions")
    op.drop_index("ix_departments_asset_id", table_name="departments")
