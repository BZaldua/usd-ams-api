from typing import Dict, List, Optional

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from .models import Asset, Department, Version


class AssetRepository:
    """Handles all database persistence and queries for Assets and related entities."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_all_departments(self, asset_id: int) -> List[Department]:
        """Fetch all Departments"""
        query = select(Department).where(Department.asset_id == asset_id)
        result = await self.session.execute(query)
        return result.scalars().all()

    async def get_department(self, name: str, asset_id: int) -> Optional[Department]:
        """Fetch a Department by ID."""
        query = select(Department).where(
            Department.name == name, Department.asset_id == asset_id
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def add_department(self, name: str, asset_id: int) -> Department:
        department = Department(name=name, asset_id=asset_id)
        self.session.add(department)
        await self.session.commit()
        await self.session.refresh(department)
        return department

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
        return result.scalar_one_or_none()

    async def add_asset(self, name: str, type: str) -> Asset:
        asset = Asset(name=name, asset_type=type)
        self.session.add(asset)
        await self.session.commit()
        await self.session.refresh(asset)
        return asset

    async def get_versions_by_asset_id_and_department_id(
        self, asset_id: int, department_id: int
    ) -> List[Version]:
        """Get all versions of a specific asset through Departments"""
        query = (
            select(Version)
            .options(selectinload(Version.review))
            .where(Department.asset_id == asset_id, Department.id == department_id)
        )
        result = await self.session.execute(query)
        return result.scalars().all()

    async def get_version_by_asset_id_department_name_and_version_number(
        self, asset_id: int, department_id: int, version_number: int
    ) -> Optional[Version]:
        """Retrieve the single most recent version using native DB ordering (LIMIT 1)."""
        query = (
            select(Version)
            .where(
                Asset.id == asset_id,
                Department.id == department_id,
                Version.version_number == version_number,
            )
            .order_by(Version.version_number.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_version_with_review(self, version_id: int) -> Optional[Version]:
        """Fetch a specific Version eagerly loading its associated Review record."""
        query = (
            select(Version).options(joinedload(Version.review)).filter_by(id=version_id)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_latest_version(
        self, asset_id: int, department_id: id
    ) -> Optional[Version]:
        """Retrieve the single most recent version using native DB ordering (LIMIT 1)."""
        query = (
            select(Version)
            .join(Version.department)
            .join(Department.asset)
            .filter(Asset.id == asset_id, Department.id == department_id)
            .order_by(Version.version_number.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def exists_asset_with_departments(
        self, asset_id: int, requiered_departments: List[str]
    ) -> bool:
        query = (
            select(func.count(Department.id))
            .where(Department.asset_id == asset_id)
            .where(Department.name.in_(requiered_departments))
        )

        result = await self.session.execute(query)
        count = result.scalar()
        return count >= len(requiered_departments)

    async def get_latest_components_by_asset(self, asset_id: int) -> Dict[str, str]:
        """Retrieves the storage_key of the highest version_number for each department within a specific asset."""
        subquery = (
            select(
                Version.department_id,
                func.max(Version.version_number).label("max_version"),
            )
            .join(Department)
            .where(Department.asset_id == asset_id)
            .group_by(Version.department_id)
            .subquery()
        )

        query = (
            select(Department.name, Version.storage_key)
            .join(Department, Department.id == Version.department_id)
            .join(
                subquery,
                (Version.department_id == subquery.c.department_id)
                & (Version.version_number == subquery.c.max_version),
            )
        )

        result = await self.session.execute(query)
        rows = result.all()
        return {row.name: row.storage_key for row in rows}
