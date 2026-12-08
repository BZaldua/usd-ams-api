from typing import Dict, List, Optional

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from .models import Asset, Department, Review, Version


class AssetRepository:
    """Handles all database persistence and queries for Assets and related entities."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_all_departments(self, asset_id: int) -> List[Department]:
        """Fetch all Departments for a given asset."""
        query = select(Department).where(Department.asset_id == asset_id).order_by(Department.name.asc())
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_department(self, name: str, asset_id: int) -> Optional[Department]:
        """Fetch a Department by name and asset ID."""
        query = select(Department).where(
            Department.name == name, Department.asset_id == asset_id
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def add_department(
        self, name: str, asset_id: int, commit: bool = True
    ) -> Department:
        department = Department(name=name, asset_id=asset_id)
        self.session.add(department)
        if commit:
            await self.session.commit()
            await self.session.refresh(department)
        else:
            await self.session.flush()
        return department

    async def get_all_assets(self) -> List[Asset]:
        """Fetch all assets."""
        query = select(Asset).order_by(Asset.id.asc())
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_asset_types(self) -> List[str]:
        """Get list of all distinct Asset types."""
        query = select(distinct(Asset.asset_type)).order_by(Asset.asset_type.asc())
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_asset_by_id(self, id: int) -> Optional[Asset]:
        """Search an Asset by ID."""
        query = select(Asset).where(Asset.id == id)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_asset_by_name(self, name: str) -> Optional[Asset]:
        """Fetch an Asset directly by its unique name."""
        query = select(Asset).filter_by(name=name)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def add_asset(self, name: str, asset_type: str) -> Asset:
        asset = Asset(name=name, asset_type=asset_type)
        self.session.add(asset)
        await self.session.commit()
        await self.session.refresh(asset)
        return asset

    async def get_versions_by_asset_id_and_department_id(
        self, asset_id: int, department_id: int
    ) -> List[Version]:
        """Get all versions of a specific department belonging to an asset."""
        query = (
            select(Version)
            .join(Version.department)
            .options(selectinload(Version.review))
            .where(
                Department.asset_id == asset_id,
                Version.department_id == department_id,
            )
            .order_by(Version.version_number.asc())
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_version_by_asset_and_department(
        self, asset_id: int, department_id: int, version_number: int
    ) -> Optional[Version]:
        """Retrieve a specific version scoped strictly by asset, department, and version number."""
        query = (
            select(Version)
            .join(Version.department)
            .options(joinedload(Version.review))
            .where(
                Department.asset_id == asset_id,
                Version.department_id == department_id,
                Version.version_number == version_number,
            )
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
        self, asset_id: int, department_id: int
    ) -> Optional[Version]:
        """Retrieve the single most recent version using native DB ordering (LIMIT 1)."""
        query = (
            select(Version)
            .join(Version.department)
            .where(
                Department.asset_id == asset_id,
                Version.department_id == department_id,
            )
            .order_by(Version.version_number.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def exists_asset_with_departments(
        self,
        asset_id: int,
        required_departments: List[str],
        approved_only: bool = True,
    ) -> bool:
        """Verify that every required department exists and has at least one valid version."""
        unique_depts = set(required_departments)
        if not unique_depts:
            return False

        query = (
            select(func.count(distinct(Department.id)))
            .join(Version, Version.department_id == Department.id)
        )
        if approved_only:
            query = query.join(Review, Review.version_id == Version.id).where(
                Review.status == "Approved"
            )

        query = query.where(
            Department.asset_id == asset_id,
            Department.name.in_(unique_depts),
        )

        result = await self.session.execute(query)
        count = result.scalar() or 0
        return count == len(unique_depts)

    async def get_latest_components_by_asset(
        self, asset_id: int, approved_only: bool = True
    ) -> Dict[str, str]:
        """Retrieve the storage_key of the highest valid version_number for each department."""
        filters = [Department.asset_id == asset_id]
        if approved_only:
            filters.append(Review.status == "Approved")

        subquery = (
            select(
                Version.department_id,
                func.max(Version.version_number).label("max_version"),
            )
            .join(Department, Department.id == Version.department_id)
            .join(Review, Review.version_id == Version.id)
            .where(*filters)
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
