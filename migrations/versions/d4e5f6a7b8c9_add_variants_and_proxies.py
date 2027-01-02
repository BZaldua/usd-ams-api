"""add_variants_and_proxies

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-30 16:05:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add variant_name/proxy columns to versions and variants_manifest to master_assemblies."""
    op.add_column(
        "versions",
        sa.Column(
            "variant_name",
            sa.String(length=64),
            nullable=False,
            server_default="default",
        ),
    )
    op.create_index(
        op.f("ix_versions_variant_name"),
        "versions",
        ["variant_name"],
        unique=False,
    )
    op.add_column(
        "versions",
        sa.Column(
            "generate_proxy",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )
    op.add_column(
        "versions",
        sa.Column(
            "has_proxy",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.drop_constraint("uq_department_version", "versions", type_="unique")
    op.create_unique_constraint(
        "uq_department_variant_version",
        "versions",
        ["department_id", "variant_name", "version_number"],
    )

    op.add_column(
        "master_assemblies",
        sa.Column(
            "variants_manifest",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    """Revert variant_name, proxy flags, and variants_manifest changes."""
    op.drop_column("master_assemblies", "variants_manifest")
    op.drop_constraint("uq_department_variant_version", "versions", type_="unique")
    op.create_unique_constraint(
        "uq_department_version",
        "versions",
        ["department_id", "version_number"],
    )
    op.drop_column("versions", "has_proxy")
    op.drop_column("versions", "generate_proxy")
    op.drop_index(op.f("ix_versions_variant_name"), table_name="versions")
    op.drop_column("versions", "variant_name")
