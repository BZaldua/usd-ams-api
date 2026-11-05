import os
from pathlib import Path
from typing import List

from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from src.database.models import Asset, Department, Review, Version
from src.database.repository import AssetRepository
from src.exceptions import (
    AssetNotFoundError,
    DepartmentNotFoundError,
    MasterFileNotFoundError,
    ReviewStatusChangeNotAllowedError,
    StorageFileNotFoundError,
    UsdValidationError,
    VersionsNotFoundError,
)
from src.storage.storage import StorageClientProtocol
from src.usd.core import UsdCore
from src.worker.worker import worker_app


class UsdAMS:
    """Main Facade orchestrating Database, Object Storage, and USD integrations."""

    def __init__(self, session: AsyncSession, storage_client: StorageClientProtocol):
        """
        Injects the active request-scoped database session and storage client.
        """
        self.session = session
        self.storage = storage_client
        self.repo = AssetRepository(session)

    async def list_departments(self, asset_id: int) -> List[str]:
        """Get list of all Departments"""
        departments = await self.repo.get_all_departments(asset_id)
        return [d.name for d in departments]

    async def list_assets(self) -> List[Asset]:
        """Get list of all Assets"""
        return await self.repo.get_all_assets()

    async def list_asset_types(self) -> List[str]:
        """Get list of types of Assets"""
        return await self.repo.get_asset_types()

    async def get_versions_for_asset_and_department(
        self, asset: Asset, department: Department
    ) -> List[Version]:
        """Get a list of Versions of a specific Department - Asset"""
        return await self.repo.get_versions_by_asset_id_and_department_id(
            asset.id, department.id
        )

    async def get_department(self, department_name: str, asset_id: int) -> Department:
        """Get a specific Department info"""
        department = await self.repo.get_department(department_name, asset_id)
        if not department:
            raise DepartmentNotFoundError()
        return department

    async def get_or_create_department(
        self, department_name: str, asset_id: int
    ) -> Department:
        try:
            return await self.get_department(department_name, asset_id)
        except DepartmentNotFoundError:
            department = await self.repo.add_department(department_name, asset_id)
            return department

    async def get_asset(self, asset_id: int) -> Asset:
        """Get Asset data"""
        asset = await self.repo.get_asset_by_id(asset_id)
        if not asset:
            raise AssetNotFoundError(asset_id)
        return asset

    async def save_asset(self, name: str, asset_type: str) -> Asset:
        """Save a new unique Asset or return the existing matching asset record."""
        existing = await self.repo.get_asset_by_name(name)
        if existing:
            return existing

        return await self.repo.add_asset(name, asset_type)

    async def publish_version(
        self,
        asset: Asset,
        department: Department,
        local_usd_path: str,
        author: str,
        comment: str = "",
    ) -> Version:
        """
        Automate USD ingestion pipeline:
        1. Validate raw USD parameters out-of-transaction.
        2. Verify database links and safely map departments.
        3. Evaluate tracking numbers via DB history.
        4. Apply asset updates to filesystem.
        5. Upload file contents to Cloud Storage.
        6. Commit structured schema values to operational databases.
        """
        try:
            sanity_errors = UsdCore.sanity_check(local_usd_path)
            if sanity_errors:
                raise UsdValidationError(sanity_errors)

            usd_meta = UsdCore.extract_metadata(local_usd_path)
            ext = usd_meta["usd_format"]

            latest_version = await self.repo.get_latest_version(asset.id, department.id)
            next_version_num = (
                (latest_version.version_number + 1) if latest_version else 1
            )
            version_str = f"v{next_version_num:03d}"

            # Handle local system file writes and storage interactions
            UsdCore.add_metadata(local_usd_path, version_str, author)

            storage_key = f"assets/{asset.name}/{department.name}/{asset.name}_{department.name}_{version_str}.{ext}"
            self.storage.upload_file(local_usd_path, storage_key)

            # Persist DB Transaction
            version_entry = Version(
                department_id=department.id,
                version_number=next_version_num,
                storage_key=storage_key,
                usd_format=ext,
                up_axis=usd_meta["up_axis"],
                author=author,
                comment=comment,
                review=Review(status="Pending"),
            )
            self.session.add(version_entry)
            await self.session.commit()

            version_with_review = await self.repo.get_version_with_review(
                version_entry.id
            )

            worker_app.send_task("tasks.build_master", args=[asset.id])

            return version_with_review
        except Exception:
            await self.session.rollback()
            raise

    async def add_review_to_version(
        self,
        asset: Asset,
        department: Department,
        version_number: int,
        status: str,
        reviewer: str = None,
        review_comment: str = None,
    ) -> Version:
        version: Version = (
            await self.repo.get_version_by_asset_id_department_name_and_version_number(
                asset.id, department.id, version_number
            )
        )
        if not version:
            raise VersionsNotFoundError(asset.name, department.name)

        await self.session.refresh(version, ["review"])

        if not self._can_review_change_status(version.review.status, status):
            raise ReviewStatusChangeNotAllowedError(version.review.status, status)

        version.review.status = status
        version.review.reviewer = reviewer
        version.review.comment = review_comment

        await self.session.commit()
        await self.session.refresh(version, ["review"])

        return version

    def _can_review_change_status(self, old_status, new_status) -> bool:
        allowed_transitions = {
            "Pending": {"In progress"},
            "In progress": {"Approved", "Rejected"},
        }
        return new_status in allowed_transitions.get(old_status, set())

    async def resolve_asset(self, asset: Asset, download_dir: str) -> str:
        """Resolve database references and download the latest asset version locally."""

        exists_master = await self.repo.exists_asset_with_departments(
            asset.id, settings.MASTER_DEPENDENCIES
        )
        if not exists_master:
            raise MasterFileNotFoundError()

        master_key = f"{asset.name}.usda"
        dest_path = Path(download_dir) / master_key

        try:
            self.storage.download_file(master_key, str(dest_path))
            return str(dest_path)
        except FileNotFoundError:
            raise StorageFileNotFoundError(master_key)

    async def build_master_usd(self, asset_id: int) -> str | None:
        dependencies_exist = await self.repo.exists_asset_with_departments(
            asset_id, settings.MASTER_DEPENDENCIES
        )
        if not dependencies_exist:
            return None

        asset = await self.repo.get_asset_by_id(asset_id)

        latest_versions_routes = await self.repo.get_latest_components_by_asset(
            asset_id
        )
        master_path = UsdCore.create_master(asset.name, latest_versions_routes)
        if not master_path:
            return None

        object_storage_path = f"/assets/{asset.name}/{os.path.basename(master_path)}"
        self.storage.upload_file(master_path, object_storage_path)
        os.remove(master_path)
