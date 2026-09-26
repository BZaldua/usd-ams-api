from typing import List, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload, selectinload

from .models import Asset, Department, Version


class AssetRepository:
    """Handles all database persistence and queries for Assets and related entities."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_name(self, name: str) -> Optional[Asset]:
        """Fetch an Asset directly by its unique name."""
        stmt = select(Asset).filter_by(name=name)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_all_with_relations(self) -> List[Asset]:
        """Fetch all assets alongside deeply loaded departments, versions, and reviews."""
        stmt = select(Asset).options(
            selectinload(Asset.departments)
            .selectinload(Department.versions)
            .selectinload(Version.review)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_department(
        self, asset_id: int, dept_name: str
    ) -> Optional[Department]:
        """Fetch a specific Department linked to an Asset ID."""
        stmt = select(Department).filter_by(asset_id=asset_id, name=dept_name)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_latest_version(
        self, asset_name: str, department_name: str
    ) -> Optional[Version]:
        """Retrieve the single most recent version using native DB ordering (LIMIT 1)."""
        stmt = (
            select(Version)
            .join(Version.department)
            .join(Department.asset)
            .filter(Asset.name == asset_name, Department.name == department_name)
            .order_by(Version.version_number.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_version_with_review(self, version_id: int) -> Optional[Version]:
        """Fetch a specific Version eagerly loading its associated Review record."""
        stmt = (
            select(Version).options(joinedload(Version.review)).filter_by(id=version_id)
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()
