"""add_master_preview_key

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-16 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add preview_storage_key to master_assemblies."""
    op.add_column(
        "master_assemblies",
        sa.Column("preview_storage_key", sa.String(length=512), nullable=True),
    )
    op.create_unique_constraint(
        "uq_master_assemblies_preview_storage_key",
        "master_assemblies",
        ["preview_storage_key"],
    )


def downgrade() -> None:
    """Remove preview_storage_key from master_assemblies."""
    op.drop_constraint(
        "uq_master_assemblies_preview_storage_key",
        "master_assemblies",
        type_="unique",
    )
    op.drop_column("master_assemblies", "preview_storage_key")
