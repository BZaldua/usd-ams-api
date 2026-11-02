from pathlib import Path
from typing import List

from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from src.database.models import Asset, Department, Review, Version
from src.database.repository import AssetRepository
from src.exceptions import (
    AssetNotFoundError,
    DepartmentNotFoundError,
    ReviewStatusChangeNotAllowedError,
    UsdValidationError,
    VersionsNotFoundError,
)
from src.storage.storage import StorageClientProtocol
from src.usd.core import UsdCore


class UsdAMS:
    """Main Facade orchestrating Database, Object Storage, and USD integrations."""

    def __init__(self, session: AsyncSession, storage_client: StorageClientProtocol):
        """
        Injects the active request-scoped database session and storage client.
        """
        self.session = session
        self.storage = storage_client
        self.repo = AssetRepository(session)

    async def list_departments(self) -> List[Department]:
        """Get list of all Departments"""
        return await self.repo.get_all_departments()

    async def list_assets(self) -> List[Asset]:
        """Get list of all Assets"""
        return await self.repo.get_all_assets()

    async def list_asset_types(self) -> List[str]:
        """Get list of types of Assets"""
        return await self.repo.get_asset_types()

    async def get_versions_for_asset(self, asset_id: int) -> List[Version]:
        """Get list of Versions of an Asset by ID"""
        asset = await self.repo.get_asset_by_id(asset_id)
        if not asset:
            raise AssetNotFoundError(asset_id)

        return await self.repo.get_versions_by_asset_id(asset_id)

    async def get_department(self, department_id: int) -> Department:
        """Get a specific Department info"""
        department = await self.repo.get_department_by_id(department_id)
        if not department:
            raise DepartmentNotFoundError()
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

        new_asset = Asset(name=name, asset_type=asset_type)
        self.session.add(new_asset)
        await self.session.commit()
        await self.session.refresh(new_asset)
        return new_asset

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

            return await self.repo.get_version_with_review(version_entry.id)
        except Exception:
            await self.session.rollback()
            raise

    async def get_latest_version_path(
        self, asset_name: str, department_name: str, download_dir: str
    ) -> str:
        """Resolve database references and download the latest asset version locally."""
        asset = await self.repo.get_asset_by_name(asset_name)
        if not asset:
            raise AssetNotFoundError(asset_name)

        latest = await self.repo.get_latest_version(asset_name, department_name)
        if not latest:
            raise VersionsNotFoundError(asset_name, department_name)

        version_str = f"v{latest.version_number:03d}"
        dest_path = (
            Path(download_dir)
            / f"{asset_name}_{department_name}_{version_str}.{latest.usd_format}"
        )

        self.storage.download_file(latest.storage_key, str(dest_path))
        return str(dest_path)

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
            await self.repo.get_version_by_asset_id_department_id_and_version_number(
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
