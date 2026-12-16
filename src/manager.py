import asyncio
import logging
import os
import posixpath
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, List

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from src.database.models import (
    Asset,
    AssetDependency,
    Department,
    MasterAssembly,
    Review,
    Version,
)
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


def sanitize_relative_path(raw_path: str) -> str:
    """Normalize a relative dependency path and block traversal or absolute paths."""
    normalized = raw_path.replace("\\", "/").strip()
    normalized = posixpath.normpath(normalized)
    if (
        not normalized
        or normalized in (".", "..")
        or normalized.startswith("/")
        or normalized.startswith("../")
        or ":" in normalized.split("/")[0]
    ):
        raise ValueError(f"Invalid relative dependency path: '{raw_path}'.")
    return normalized.lstrip("./")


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
        dependency_files: list[tuple[str, str, int]] | None = None,
    ) -> Version:
        """
        Automate USD ingestion pipeline:
        1. Validate raw USD parameters and studio standards out-of-transaction.
        2. Resolve or create department inside the active transaction.
        3. Acquire pessimistic row lock on department for non-destructive versioning.
        4. Inject layer tracking metadata, compute SHA-256, and upload USD + dependencies.
        5. Commit structured schema values to PostgreSQL (compensating storage on error).
        """
        sanity_errors = await asyncio.to_thread(UsdCore.sanity_check, local_usd_path)
        if sanity_errors:
            raise UsdValidationError(sanity_errors)

        usd_meta = await asyncio.to_thread(UsdCore.extract_metadata, local_usd_path)
        ext = usd_meta["usd_format"]

        sanitized_deps: list[tuple[str, str, int]] = []
        for raw_rel, dep_local_path, size_bytes in dependency_files or []:
            sanitized_deps.append(
                (sanitize_relative_path(raw_rel), dep_local_path, size_bytes)
            )

        uploaded_keys: list[str] = []
        try:
            department = await self.get_or_create_department(
                department_name, asset.id, commit=False
            )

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
            usd_checksum = await asyncio.to_thread(
                UsdCore.compute_sha256, local_usd_path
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
            uploaded_keys.append(storage_key)

            version_entry = Version(
                department_id=department.id,
                version_number=next_version_num,
                storage_key=storage_key,
                usd_format=ext,
                up_axis=usd_meta["up_axis"],
                meters_per_unit=usd_meta["meters_per_unit"],
                checksum_sha256=usd_checksum,
                author=author,
                comment=comment,
                review_status="Pending",
                reviews=[Review(status="Pending")],
            )
            self.session.add(version_entry)
            await self.session.flush()

            for rel_path, dep_local_path, size_bytes in sanitized_deps:
                dep_checksum = await asyncio.to_thread(
                    UsdCore.compute_sha256, dep_local_path
                )
                dep_storage_key = (
                    f"assets/{asset.name}/{department.name}/dependencies/"
                    f"{version_str}/{rel_path}"
                )
                if await asyncio.to_thread(self.storage.file_exists, dep_storage_key):
                    raise RuntimeError(
                        f"Non-destructive storage guard: dependency '{dep_storage_key}' already exists."
                    )
                await asyncio.to_thread(
                    self.storage.upload_file, dep_local_path, dep_storage_key
                )
                uploaded_keys.append(dep_storage_key)

                await self.repo.add_dependency(
                    version_id=version_entry.id,
                    relative_path=rel_path,
                    storage_key=dep_storage_key,
                    checksum_sha256=dep_checksum,
                    size_bytes=size_bytes,
                )

            await self.session.commit()
        except Exception:
            await self.session.rollback()
            for key in uploaded_keys:
                try:
                    await asyncio.to_thread(self.storage.delete_file, key)
                except Exception as cleanup_exc:
                    logger.error(
                        "Failed to compensate uploaded storage object '%s': %s",
                        key,
                        cleanup_exc,
                    )
            raise

        return await self.repo.get_version_with_review(version_entry.id)

    async def attach_dependency_to_version(
        self,
        asset: Asset,
        department: Department,
        version_number: int,
        relative_path: str,
        local_path: str,
        size_bytes: int,
    ) -> AssetDependency:
        """Attach an immutable external dependency (texture, UDIM, sub-asset) to an existing version."""
        version = await self.repo.get_version_by_asset_and_department(
            asset.id, department.id, version_number
        )
        if not version:
            raise VersionsNotFoundError(asset.name, department.name, version_number)

        clean_rel = sanitize_relative_path(relative_path)
        version_str = f"v{version_number:03d}"
        dep_storage_key = (
            f"assets/{asset.name}/{department.name}/dependencies/"
            f"{version_str}/{clean_rel}"
        )

        if await asyncio.to_thread(self.storage.file_exists, dep_storage_key):
            raise RuntimeError(
                f"Non-destructive storage guard: dependency '{dep_storage_key}' already exists."
            )

        checksum = await asyncio.to_thread(UsdCore.compute_sha256, local_path)
        await asyncio.to_thread(self.storage.upload_file, local_path, dep_storage_key)

        try:
            dep = await self.repo.add_dependency(
                version_id=version.id,
                relative_path=clean_rel,
                storage_key=dep_storage_key,
                checksum_sha256=checksum,
                size_bytes=size_bytes,
            )
            await self.session.commit()
            await self.session.refresh(dep)
            return dep
        except Exception:
            await self.session.rollback()
            try:
                await asyncio.to_thread(self.storage.delete_file, dep_storage_key)
            except Exception as cleanup_exc:
                logger.error(
                    "Failed to compensate dependency object '%s': %s",
                    dep_storage_key,
                    cleanup_exc,
                )
            raise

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

        current_status = version.review_status
        if not self._can_review_change_status(current_status, status):
            raise ReviewStatusChangeNotAllowedError(current_status, status)

        new_review = Review(
            status=status,
            reviewer=reviewer,
            comment=review_comment,
            version_id=version.id,
        )
        self.session.add(new_review)
        version.review_status = status

        await self.session.commit()
        updated_version = await self.repo.get_version_with_review(version.id)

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

        return updated_version

    def _can_review_change_status(self, old_status: str, new_status: str) -> bool:
        allowed_transitions = {
            "Pending": {"In progress", "Approved", "Rejected"},
            "In progress": {"Approved", "Rejected"},
        }
        return new_status in allowed_transitions.get(old_status, set())

    async def resolve_asset(self, asset: Asset, download_dir: str) -> str:
        """
        Download the exact latest immutable MasterAssembly and every layer/dependency
        explicitly referenced inside it, returning a self-contained USDZ package.
        """
        latest_master = await self.repo.get_latest_master_assembly(asset.id)
        if not latest_master:
            raise MasterFileNotFoundError(settings.MASTER_DEPENDENCIES)

        staging_dir = Path(download_dir) / f"resolve_{asset.id}_{uuid.uuid4().hex}"
        staging_dir.mkdir(parents=True, exist_ok=True)
        usdz_dest_path = Path(download_dir) / f"{asset.name}_{uuid.uuid4().hex}.usdz"

        try:
            local_master_path = staging_dir / os.path.basename(latest_master.storage_key)
            try:
                await asyncio.to_thread(
                    self.storage.download_file,
                    latest_master.storage_key,
                    str(local_master_path),
                )
            except FileNotFoundError as exc:
                raise StorageFileNotFoundError(latest_master.storage_key) from exc

            rel_component_paths = await asyncio.to_thread(
                UsdCore.extract_master_dependencies, str(local_master_path)
            )
            asset_prefix = f"assets/{asset.name}/"
            component_storage_keys: list[str] = []

            for rel_path in rel_component_paths:
                clean_rel = rel_path.removeprefix("./")
                storage_key = f"{asset_prefix}{clean_rel}"
                component_storage_keys.append(storage_key)

                component_dest = staging_dir / clean_rel
                component_dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    await asyncio.to_thread(
                        self.storage.download_file, storage_key, str(component_dest)
                    )
                except FileNotFoundError as exc:
                    raise StorageFileNotFoundError(storage_key) from exc

            # Download any registered external dependencies (textures, UDIMs) for those exact component versions
            ext_deps = await self.repo.get_dependencies_by_storage_keys(
                component_storage_keys
            )
            for dep in ext_deps:
                # Extract department folder from storage_key: assets/{asset}/{dept}/dependencies/...
                parts = dep.storage_key.removeprefix(asset_prefix).split("/", 1)
                dept_folder = parts[0] if parts else ""
                dep_dest = staging_dir / dept_folder / dep.relative_path
                dep_dest.parent.mkdir(parents=True, exist_ok=True)
                try:
                    await asyncio.to_thread(
                        self.storage.download_file, dep.storage_key, str(dep_dest)
                    )
                except FileNotFoundError as exc:
                    raise StorageFileNotFoundError(dep.storage_key) from exc

            await asyncio.to_thread(
                UsdCore.create_usdz_package,
                str(local_master_path),
                str(usdz_dest_path),
            )
            return str(usdz_dest_path)
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)

    async def resolve_asset_manifest(self, asset: Asset) -> dict[str, Any]:
        """Return pre-signed URLs and SHA-256 checksums for DCC / ArResolver consumption."""
        latest_master = await self.repo.get_latest_master_assembly(asset.id)
        if not latest_master:
            raise MasterFileNotFoundError(settings.MASTER_DEPENDENCIES)

        with tempfile.TemporaryDirectory() as tmp_dir:
            local_master_path = Path(tmp_dir) / os.path.basename(
                latest_master.storage_key
            )
            try:
                await asyncio.to_thread(
                    self.storage.download_file,
                    latest_master.storage_key,
                    str(local_master_path),
                )
            except FileNotFoundError as exc:
                raise StorageFileNotFoundError(latest_master.storage_key) from exc

            rel_component_paths = await asyncio.to_thread(
                UsdCore.extract_master_dependencies, str(local_master_path)
            )

        asset_prefix = f"assets/{asset.name}/"
        component_storage_keys = [
            f"{asset_prefix}{rel_path.removeprefix('./')}"
            for rel_path in rel_component_paths
        ]
        component_checksums = await self.repo.get_checksums_by_storage_keys(
            component_storage_keys
        )

        component_items: list[dict[str, Any]] = []
        expires_in = settings.PRESIGNED_URL_EXPIRY_SECONDS

        for rel_path, storage_key in zip(rel_component_paths, component_storage_keys):
            url = await asyncio.to_thread(
                self.storage.generate_presigned_url, storage_key, expires_in
            )
            component_items.append(
                {
                    "relative_path": rel_path,
                    "storage_key": storage_key,
                    "url": url,
                    "checksum_sha256": component_checksums.get(storage_key),
                }
            )

        ext_deps = await self.repo.get_dependencies_by_storage_keys(
            component_storage_keys
        )
        dep_items: list[dict[str, Any]] = []
        for dep in ext_deps:
            dep_url = await asyncio.to_thread(
                self.storage.generate_presigned_url, dep.storage_key, expires_in
            )
            dep_items.append(
                {
                    "relative_path": dep.relative_path,
                    "storage_key": dep.storage_key,
                    "url": dep_url,
                    "checksum_sha256": dep.checksum_sha256,
                }
            )

        master_url = await asyncio.to_thread(
            self.storage.generate_presigned_url, latest_master.storage_key, expires_in
        )

        return {
            "asset_id": asset.id,
            "asset_name": asset.name,
            "master_version": latest_master.version_number,
            "master_storage_key": latest_master.storage_key,
            "master_url": master_url,
            "master_checksum_sha256": latest_master.checksum_sha256,
            "components": component_items,
            "dependencies": dep_items,
        }

    async def build_master_usd(self, asset_id: int) -> str | None:
        """Build and persist an immutable versioned MasterAssembly from approved components."""
        dependencies_exist = await self.repo.exists_asset_with_departments(
            asset_id, settings.MASTER_DEPENDENCIES, approved_only=True
        )
        if not dependencies_exist:
            return None

        # Lock the asset row so sequential master version numbering cannot race
        await self.session.execute(
            select(Asset.id).where(Asset.id == asset_id).with_for_update()
        )

        asset = await self.repo.get_asset_by_id(asset_id)
        if not asset:
            return None

        component_versions = await self.repo.get_latest_component_versions_by_asset(
            asset_id, approved_only=True
        )
        if not all(dep in component_versions for dep in settings.MASTER_DEPENDENCIES):
            return None

        next_master_num = await self.repo.get_next_master_version_number(asset_id)
        master_ver_str = f"v{next_master_num:03d}"

        base_component = component_versions.get("model") or next(
            iter(component_versions.values())
        )
        storage_routes = {
            dept: ver.storage_key for dept, ver in component_versions.items()
        }
        version_snapshot = {
            dept: ver.version_number for dept, ver in component_versions.items()
        }

        uploaded_key: str | None = None
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                master_path = await asyncio.to_thread(
                    UsdCore.create_master,
                    asset.name,
                    storage_routes,
                    tmp_dir,
                    master_ver_str,
                    base_component.up_axis,
                    base_component.meters_per_unit,
                )
                master_checksum = await asyncio.to_thread(
                    UsdCore.compute_sha256, master_path
                )
                object_storage_path = (
                    f"assets/{asset.name}/{os.path.basename(master_path)}"
                )
                if await asyncio.to_thread(
                    self.storage.file_exists, object_storage_path
                ):
                    raise RuntimeError(
                        f"Non-destructive storage guard: master '{object_storage_path}' already exists."
                    )

                await asyncio.to_thread(
                    self.storage.upload_file, master_path, object_storage_path
                )
                uploaded_key = object_storage_path

            master_record = MasterAssembly(
                asset_id=asset.id,
                version_number=next_master_num,
                storage_key=uploaded_key,
                checksum_sha256=master_checksum,
                component_versions=version_snapshot,
            )
            self.session.add(master_record)
            await self.session.commit()
            return uploaded_key
        except Exception:
            await self.session.rollback()
            if uploaded_key:
                try:
                    await asyncio.to_thread(self.storage.delete_file, uploaded_key)
                except Exception as cleanup_exc:
                    logger.error(
                        "Failed to compensate master object '%s': %s",
                        uploaded_key,
                        cleanup_exc,
                    )
            raise
