from typing import List, Optional

from sqlalchemy import distinct, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from .models import Asset, Department, Version


class AssetRepository:
    """Handles all database persistence and queries for Assets and related entities."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_all_departments(self) -> List[Department]:
        """Fetch all Departments"""
        query = select(Department)
        result = await self.session.execute(query)
        return result.scalars().all()

    async def get_department_by_asset_id_and_department_name(
        self, asset_id: int, dept_name: str
    ) -> Optional[Department]:
        """Fetch a specific Department linked to an Asset ID."""
        stmt = select(Department).filter_by(asset_id=asset_id, name=dept_name)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def get_all_assets(self) -> List[Asset]:
        """Fetch all assets"""
        query = select(Asset)
        result = await self.session.execute(query)
        return result.scalars().all()

    async def get_asset_types(self) -> List[str]:
        """Get list of all Asset types"""
        query = select(distinct(Asset.asset_type))
        result = await self.session.execute(query)
        return result.scalars().all()

    async def get_asset_by_id(self, id: int) -> Optional[Asset]:
        """Search an Asset by ID"""
        query = select(Asset).where(Asset.id == id)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_asset_by_name(self, name: str) -> Optional[Asset]:
        """Fetch an Asset directly by its unique name."""
        query = select(Asset).filter_by(name=name)
        result = await self.session.execute(query)
        return result.scalars().first()

    async def get_versions_by_asset_id(self, asset_id: int) -> List[Version]:
        """Get all versions of a specific asset through Departments"""
        query = (
            select(Version)
            .options(selectinload(Version.review))
            .join(Department, Version.department_id == Department.id)
            .where(Department.asset_id == asset_id)
            # .options(selectinload(Version.department))
        )
        result = await self.session.execute(query)
        return result.scalars().all()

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
