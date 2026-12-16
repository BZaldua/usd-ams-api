from typing import Dict, List, Optional

from sqlalchemy import Select, distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from .models import Asset, AssetDependency, Department, MasterAssembly, Version


class AssetRepository:
    """Handles all database persistence and queries for Assets and related entities."""

    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _version_base_query() -> Select[tuple[Version]]:
        """Base Version query joined with Department and eager-loaded Reviews/Dependencies."""
        return (
            select(Version)
            .join(Version.department)
            .options(selectinload(Version.reviews), selectinload(Version.dependencies))
        )

    async def get_all_departments(self, asset_id: int) -> List[Department]:
        """Fetch all Departments for a given asset."""
        query = (
            select(Department)
            .where(Department.asset_id == asset_id)
            .order_by(Department.name.asc())
        )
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
        """Create and persist or flush a new Department row."""
        department = Department(name=name, asset_id=asset_id)
        self.session.add(department)
        if commit:
            await self.session.commit()
            await self.session.refresh(department)
        else:
            await self.session.flush()
        return department

    async def get_all_assets(self) -> List[Asset]:
        """Fetch all assets ordered by ID."""
        query = select(Asset).order_by(Asset.id.asc())
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_asset_types(self) -> List[str]:
        """Get list of all distinct Asset types."""
        query = select(distinct(Asset.asset_type)).order_by(Asset.asset_type.asc())
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_asset_by_id(self, asset_id: int) -> Optional[Asset]:
        """Search an Asset by ID."""
        query = select(Asset).where(Asset.id == asset_id)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_asset_by_name(self, name: str) -> Optional[Asset]:
        """Fetch an Asset directly by its unique name."""
        query = select(Asset).filter_by(name=name)
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def add_asset(self, name: str, asset_type: str) -> Asset:
        """Create and commit a new Asset record."""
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
            self._version_base_query()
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
        query = self._version_base_query().where(
            Department.asset_id == asset_id,
            Version.department_id == department_id,
            Version.version_number == version_number,
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_version_with_review(self, version_id: int) -> Optional[Version]:
        """Fetch a specific Version eagerly loading its Reviews and Dependencies."""
        query = (
            select(Version)
            .options(selectinload(Version.reviews), selectinload(Version.dependencies))
            .filter_by(id=version_id)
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

        query = select(func.count(distinct(Department.id))).join(
            Version, Version.department_id == Department.id
        )
        if approved_only:
            query = query.where(Version.review_status == "Approved")

        query = query.where(
            Department.asset_id == asset_id,
            Department.name.in_(unique_depts),
        )

        result = await self.session.execute(query)
        count = result.scalar() or 0
        return count == len(unique_depts)

    async def get_latest_component_versions_by_asset(
        self, asset_id: int, approved_only: bool = True
    ) -> Dict[str, Version]:
        """Retrieve the latest valid Version ORM objects keyed by department name."""
        filters = [Department.asset_id == asset_id]
        if approved_only:
            filters.append(Version.review_status == "Approved")

        subquery = (
            select(
                Version.department_id,
                func.max(Version.version_number).label("max_version"),
            )
            .join(Department, Department.id == Version.department_id)
            .where(*filters)
            .group_by(Version.department_id)
            .subquery()
        )

        query = (
            select(Department.name, Version)
            .join(Department, Department.id == Version.department_id)
            .options(selectinload(Version.dependencies))
            .join(
                subquery,
                (Version.department_id == subquery.c.department_id)
                & (Version.version_number == subquery.c.max_version),
            )
        )

        result = await self.session.execute(query)
        return {dept_name: version for dept_name, version in result.all()}

    async def get_latest_components_by_asset(
        self, asset_id: int, approved_only: bool = True
    ) -> Dict[str, str]:
        """Retrieve the storage_key of the highest valid version_number per department."""
        versions_by_dept = await self.get_latest_component_versions_by_asset(
            asset_id, approved_only=approved_only
        )
        return {dept: ver.storage_key for dept, ver in versions_by_dept.items()}

    async def get_latest_master_assembly(
        self, asset_id: int
    ) -> Optional[MasterAssembly]:
        """Fetch the most recent immutable MasterAssembly record for an asset."""
        query = (
            select(MasterAssembly)
            .where(MasterAssembly.asset_id == asset_id)
            .order_by(MasterAssembly.version_number.desc())
            .limit(1)
        )
        result = await self.session.execute(query)
        return result.scalar_one_or_none()

    async def get_next_master_version_number(self, asset_id: int) -> int:
        """Compute the next sequential master assembly version number."""
        latest = await self.get_latest_master_assembly(asset_id)
        return (latest.version_number + 1) if latest else 1

    async def add_dependency(
        self,
        version_id: int,
        relative_path: str,
        storage_key: str,
        checksum_sha256: str,
        size_bytes: int,
    ) -> AssetDependency:
        """Stage a new AssetDependency record in the current session."""
        dep = AssetDependency(
            version_id=version_id,
            relative_path=relative_path,
            storage_key=storage_key,
            checksum_sha256=checksum_sha256,
            size_bytes=size_bytes,
        )
        self.session.add(dep)
        return dep

    async def get_dependencies_by_storage_keys(
        self, storage_keys: List[str]
    ) -> List[AssetDependency]:
        """Fetch all AssetDependency records belonging to a list of component storage keys."""
        if not storage_keys:
            return []
        query = (
            select(AssetDependency)
            .join(Version, Version.id == AssetDependency.version_id)
            .where(Version.storage_key.in_(storage_keys))
        )
        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_checksums_by_storage_keys(
        self, storage_keys: List[str]
    ) -> Dict[str, str]:
        """Fetch SHA-256 checksums mapped by storage_key for a list of Version keys."""
        if not storage_keys:
            return {}
        query = select(Version.storage_key, Version.checksum_sha256).where(
            Version.storage_key.in_(storage_keys)
        )
        result = await self.session.execute(query)
        return {row.storage_key: row.checksum_sha256 for row in result.all()}
