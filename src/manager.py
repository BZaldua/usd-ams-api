import asyncio
import logging
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import List

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from src.database.models import Asset, Department, Review, Version
from src.database.repository import AssetRepository
from src.exceptions import (
    AssetConflictError,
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

logger = logging.getLogger(__name__)


class UsdAMS:
    """Main Facade orchestrating Database, Object Storage, and USD integrations."""

    def __init__(self, session: AsyncSession, storage_client: StorageClientProtocol):
        """Inject the active request-scoped database session and storage client."""
        self.session = session
        self.storage = storage_client
        self.repo = AssetRepository(session)

    async def list_departments(self, asset_id: int) -> List[str]:
        """Get list of all Departments for an asset."""
        departments = await self.repo.get_all_departments(asset_id)
        return [d.name for d in departments]

    async def list_assets(self) -> List[Asset]:
        """Get list of all Assets."""
        return await self.repo.get_all_assets()

    async def list_asset_types(self) -> List[str]:
        """Get list of types of Assets."""
        return await self.repo.get_asset_types()

    async def get_versions_for_asset_and_department(
        self, asset: Asset, department: Department
    ) -> List[Version]:
        """Get a list of Versions of a specific Department - Asset."""
        return await self.repo.get_versions_by_asset_id_and_department_id(
            asset.id, department.id
        )

    async def get_department(self, department_name: str, asset_id: int) -> Department:
        """Get a specific Department info."""
        normalized_name = department_name.strip().lower()
        department = await self.repo.get_department(normalized_name, asset_id)
        if not department:
            raise DepartmentNotFoundError(normalized_name, asset_id)
        return department

    async def get_or_create_department(
        self, department_name: str, asset_id: int, commit: bool = False
    ) -> Department:
        normalized_name = department_name.strip().lower()
        try:
            return await self.get_department(normalized_name, asset_id)
        except DepartmentNotFoundError:
            try:
                async with self.session.begin_nested():
                    return await self.repo.add_department(
                        normalized_name, asset_id, commit=commit
                    )
            except IntegrityError:
                return await self.get_department(normalized_name, asset_id)

    async def get_asset(self, asset_id: int) -> Asset:
        """Get Asset data."""
        asset = await self.repo.get_asset_by_id(asset_id)
        if not asset:
            raise AssetNotFoundError(asset_id)
        return asset

    async def save_asset(self, name: str, asset_type: str) -> Asset:
        """Save a new unique Asset or return the existing matching asset record."""
        existing = await self.repo.get_asset_by_name(name)
        if existing:
            if existing.asset_type != asset_type:
                raise AssetConflictError(name, existing.asset_type, asset_type)
            return existing

        try:
            return await self.repo.add_asset(name, asset_type)
        except IntegrityError:
            await self.session.rollback()
            existing = await self.repo.get_asset_by_name(name)
            if existing:
                if existing.asset_type != asset_type:
                    raise AssetConflictError(name, existing.asset_type, asset_type)
                return existing
            raise

    async def publish_version(
        self,
        asset: Asset,
        department_name: str,
        local_usd_path: str,
        author: str,
        comment: str = "",
    ) -> Version:
        """
        Automate USD ingestion pipeline:
        1. Validate raw USD parameters out-of-transaction.
        2. Resolve or create department inside the active transaction.
        3. Acquire pessimistic row lock on department to guarantee non-destructive versioning.
        4. Inject layer tracking metadata and upload to Object Storage.
        5. Commit structured schema values to PostgreSQL (compensating storage on error).
        """
        sanity_errors = await asyncio.to_thread(UsdCore.sanity_check, local_usd_path)
        if sanity_errors:
            raise UsdValidationError(sanity_errors)

        usd_meta = await asyncio.to_thread(UsdCore.extract_metadata, local_usd_path)
        ext = usd_meta["usd_format"]

        storage_key: str | None = None
        uploaded = False
        try:
            department = await self.get_or_create_department(
                department_name, asset.id, commit=False
            )

            # Lock the department row so concurrent publishes serialize version numbering
            await self.session.execute(
                select(Department.id)
                .where(Department.id == department.id)
                .with_for_update()
            )

            latest_version = await self.repo.get_latest_version(asset.id, department.id)
            next_version_num = (
                (latest_version.version_number + 1) if latest_version else 1
            )
            version_str = f"v{next_version_num:03d}"

            await asyncio.to_thread(
                UsdCore.add_metadata, local_usd_path, version_str, author
            )

            storage_key = (
                f"assets/{asset.name}/{department.name}/"
                f"{asset.name}_{department.name}_{version_str}.{ext}"
            )
            if await asyncio.to_thread(self.storage.file_exists, storage_key):
                raise RuntimeError(
                    f"Non-destructive storage guard: object '{storage_key}' already exists."
                )

            await asyncio.to_thread(
                self.storage.upload_file, local_usd_path, storage_key
            )
            uploaded = True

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
        except Exception:
            await self.session.rollback()
            if uploaded and storage_key:
                try:
                    await asyncio.to_thread(self.storage.delete_file, storage_key)
                except Exception as cleanup_exc:
                    logger.error(
                        "Failed to compensate uploaded storage object '%s': %s",
                        storage_key,
                        cleanup_exc,
                    )
            raise

        return await self.repo.get_version_with_review(version_entry.id)

    async def add_review_to_version(
        self,
        asset: Asset,
        department: Department,
        version_number: int,
        status: str,
        reviewer: str | None = None,
        review_comment: str | None = None,
    ) -> Version:
        version = await self.repo.get_version_by_asset_and_department(
            asset.id, department.id, version_number
        )
        if not version:
            raise VersionsNotFoundError(asset.name, department.name, version_number)

        if version.review is None:
            version.review = Review(status="Pending", version_id=version.id)

        if not self._can_review_change_status(version.review.status, status):
            raise ReviewStatusChangeNotAllowedError(version.review.status, status)

        version.review.status = status
        version.review.reviewer = reviewer
        version.review.comment = review_comment

        await self.session.commit()
        await self.session.refresh(version, ["review"])

        if status == "Approved":
            try:
                await asyncio.to_thread(
                    worker_app.send_task, "tasks.build_master", args=[asset.id]
                )
            except Exception as exc:
                logger.warning(
                    "Review approved for asset_id=%s, but failed to enqueue build_master: %s",
                    asset.id,
                    exc,
                )

        return version

    def _can_review_change_status(self, old_status: str, new_status: str) -> bool:
        allowed_transitions = {
            "Pending": {"In progress", "Approved", "Rejected"},
            "In progress": {"Approved", "Rejected"},
        }
        return new_status in allowed_transitions.get(old_status, set())

    async def resolve_asset(self, asset: Asset, download_dir: str) -> str:
        """Download approved master assembly and its sublayers, returning a self-contained USDZ."""
        exists_master = await self.repo.exists_asset_with_departments(
            asset.id, settings.MASTER_DEPENDENCIES, approved_only=True
        )
        if not exists_master:
            raise MasterFileNotFoundError(settings.MASTER_DEPENDENCIES)

        latest_components = await self.repo.get_latest_components_by_asset(
            asset.id, approved_only=True
        )

        master_key = f"assets/{asset.name}/{asset.name}.usda"
        staging_dir = Path(download_dir) / f"resolve_{asset.id}_{uuid.uuid4().hex}"
        staging_dir.mkdir(parents=True, exist_ok=True)

        usdz_dest_path = (
            Path(download_dir) / f"{asset.name}_{uuid.uuid4().hex}.usdz"
        )

        try:
            local_master_path = staging_dir / f"{asset.name}.usda"
            try:
                await asyncio.to_thread(
                    self.storage.download_file, master_key, str(local_master_path)
                )
            except FileNotFoundError as exc:
                raise StorageFileNotFoundError(master_key) from exc

            asset_prefix = f"assets/{asset.name}/"
            for storage_key in latest_components.values():
                rel_key = (
                    storage_key[len(asset_prefix) :]
                    if storage_key.startswith(asset_prefix)
                    else os.path.basename(storage_key)
                )
                component_dest = staging_dir / rel_key
                component_dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    await asyncio.to_thread(
                        self.storage.download_file, storage_key, str(component_dest)
                    )
                except FileNotFoundError as exc:
                    raise StorageFileNotFoundError(storage_key) from exc

            await asyncio.to_thread(
                UsdCore.create_usdz_package,
                str(local_master_path),
                str(usdz_dest_path),
            )
            return str(usdz_dest_path)
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)

    async def build_master_usd(self, asset_id: int) -> str | None:
        dependencies_exist = await self.repo.exists_asset_with_departments(
            asset_id, settings.MASTER_DEPENDENCIES, approved_only=True
        )
        if not dependencies_exist:
            return None

        asset = await self.repo.get_asset_by_id(asset_id)
        if not asset:
            return None

        latest_versions_routes = await self.repo.get_latest_components_by_asset(
            asset_id, approved_only=True
        )
        if not all(dep in latest_versions_routes for dep in settings.MASTER_DEPENDENCIES):
            return None

        with tempfile.TemporaryDirectory() as tmp_dir:
            master_path = await asyncio.to_thread(
                UsdCore.create_master, asset.name, latest_versions_routes, tmp_dir
            )
            if not master_path:
                return None

            object_storage_path = (
                f"assets/{asset.name}/{os.path.basename(master_path)}"
            )
            await asyncio.to_thread(
                self.storage.upload_file, master_path, object_storage_path
            )
            return object_storage_path
