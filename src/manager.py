import asyncio
import logging
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, List, Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import settings
from src.database.models import (
    Asset,
    AssetDependency,
    AssetDependencyEdge,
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
    DiffImageNotFoundError,
    MasterFileNotFoundError,
    PreviewNotFoundError,
    ReviewStatusChangeNotAllowedError,
    StorageFileNotFoundError,
    UsdValidationError,
    VersionsNotFoundError,
)
from src.preview import (
    PreviewRendererProtocol,
    ProxyGeneratorProtocol,
    compose_side_by_side_image,
)
from src.storage.paths import AssetStoragePaths, sanitize_relative_path
from src.storage.storage import StorageClientProtocol
from src.usd.core import UsdCore
from src.worker.worker import worker_app

logger = logging.getLogger(__name__)

_ALLOWED_REVIEW_TRANSITIONS: dict[str, set[str]] = {
    "Pending": {"In progress", "Approved", "Rejected"},
    "In progress": {"Approved", "Rejected"},
}

_SCENE_ASSET_TYPES: set[str] = {"set", "scene", "shot", "sequence", "environment"}
_VARIANT_NAME_RE = re.compile(r"^[a-zA-Z0-9_]+$")


def _parse_variant_selections(
    raw_variants: str | dict[str, str] | None,
) -> dict[str, str] | None:
    """Parse 'geo:damaged,shading:night' or a mapping into a validated variant dict."""
    if raw_variants is None:
        return None
    if isinstance(raw_variants, dict):
        items = raw_variants.items()
    else:
        text = raw_variants.strip()
        if not text:
            return None
        parsed_pairs: list[tuple[str, str]] = []
        for entry in text.split(","):
            entry = entry.strip()
            if not entry:
                continue
            if ":" not in entry:
                raise ValueError(
                    f"Invalid variants entry '{entry}'. Expected format 'variantSet:variantName'."
                )
            vset_name, variant_name = entry.split(":", 1)
            parsed_pairs.append((vset_name.strip(), variant_name.strip()))
        items = parsed_pairs

    result: dict[str, str] = {}
    for vset_name, variant_name in items:
        if not _VARIANT_NAME_RE.match(vset_name) or not _VARIANT_NAME_RE.match(
            variant_name
        ):
            raise ValueError(
                f"Invalid variant selector '{vset_name}:{variant_name}'. "
                "Only alphanumeric characters and underscores are allowed."
            )
        result[vset_name] = variant_name
    return result or None


def _format_variants_slug(variants: dict[str, str] | None) -> str | None:
    if not variants:
        return None
    return "_".join(f"{k}-{v}" for k, v in sorted(variants.items()))


class UsdAMS:
    """Main Facade orchestrating Database, Object Storage, and OpenUSD integrations."""

    def __init__(
        self,
        session: AsyncSession,
        storage_client: StorageClientProtocol,
        preview_renderer: PreviewRendererProtocol | None = None,
        proxy_generator: ProxyGeneratorProtocol | None = None,
    ):
        """Inject DB session, storage client, and optional preview/proxy generators."""
        self.session = session
        self.storage = storage_client
        self.preview_renderer = preview_renderer
        self.proxy_generator = proxy_generator
        self.repo = AssetRepository(session)

    # ------------------------------------------------------------------
    # Query & Metadata Operations
    # ------------------------------------------------------------------

    async def list_departments(self, asset_id: int) -> List[str]:
        """Get list of all Departments for an asset."""
        departments = await self.repo.get_all_departments(asset_id)
        return [d.name for d in departments]

    async def list_assets(self) -> List[Asset]:
        """Get list of all Assets."""
        return await self.repo.get_all_assets()

    async def list_asset_types(self) -> List[str]:
        """Get list of distinct Asset types."""
        return await self.repo.get_asset_types()

    async def get_versions_for_asset_and_department(
        self,
        asset: Asset,
        department: Department,
        variant_name: str | None = None,
    ) -> List[Version]:
        """Get all versions of a specific Asset department, optionally filtered by variant."""
        return await self.repo.get_versions_by_asset_id_and_department_id(
            asset.id, department.id, variant_name=variant_name
        )

    async def get_department(self, department_name: str, asset_id: int) -> Department:
        """Fetch a specific Department or raise DepartmentNotFoundError."""
        normalized_name = department_name.strip().lower()
        department = await self.repo.get_department(normalized_name, asset_id)
        if not department:
            raise DepartmentNotFoundError(normalized_name, asset_id)
        return department

    async def get_or_create_department(
        self, department_name: str, asset_id: int, commit: bool = False
    ) -> Department:
        """Fetch an existing Department or create it safely inside a savepoint."""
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
        """Fetch an Asset by ID or raise AssetNotFoundError."""
        asset = await self.repo.get_asset_by_id(asset_id)
        if not asset:
            raise AssetNotFoundError(asset_id)
        return asset

    async def save_asset(self, name: str, asset_type: str) -> Asset:
        """Save a new unique Asset or return the existing matching record."""
        existing = await self.repo.get_asset_by_name(name)
        if existing:
            return self._validate_existing_asset_type(existing, asset_type)

        try:
            return await self.repo.add_asset(name, asset_type)
        except IntegrityError:
            await self.session.rollback()
            existing = await self.repo.get_asset_by_name(name)
            if existing:
                return self._validate_existing_asset_type(existing, asset_type)
            raise

    @staticmethod
    def _validate_existing_asset_type(existing: Asset, requested_type: str) -> Asset:
        if existing.asset_type != requested_type:
            raise AssetConflictError(existing.name, existing.asset_type, requested_type)
        return existing

    # ------------------------------------------------------------------
    # Publishing & Dependencies
    # ------------------------------------------------------------------

    async def publish_version(
        self,
        asset: Asset,
        department_name: str,
        local_usd_path: str,
        author: str,
        comment: str = "",
        dependency_files: list[tuple[str, str, int]] | None = None,
        variant_name: str = "default",
        generate_proxy: bool = True,
    ) -> Version:
        """Validate a USD layer, lock its department, upload immutably per variant, and commit."""
        clean_variant = (variant_name or settings.DEFAULT_VARIANT_NAME).strip()
        if not _VARIANT_NAME_RE.match(clean_variant):
            raise ValueError(
                f"Invalid variant_name '{variant_name}'. "
                "Only alphanumeric characters and underscores are allowed."
            )

        sanity_errors = await asyncio.to_thread(UsdCore.sanity_check, local_usd_path)
        if sanity_errors:
            raise UsdValidationError(sanity_errors)

        usd_meta = await asyncio.to_thread(UsdCore.extract_metadata, local_usd_path)
        sanitized_deps = [
            (sanitize_relative_path(raw_rel), dep_path, size)
            for raw_rel, dep_path, size in (dependency_files or [])
        ]

        uploaded_keys: list[str] = []
        try:
            department = await self.get_or_create_department(
                department_name, asset.id, commit=False
            )
            await self._lock_department_row(department.id)

            next_num = await self._next_version_number(
                asset.id, department.id, variant_name=clean_variant
            )
            version_str = f"v{next_num:03d}"

            await asyncio.to_thread(
                UsdCore.add_metadata, local_usd_path, version_str, author
            )
            usd_checksum = await asyncio.to_thread(
                UsdCore.compute_sha256, local_usd_path
            )
            storage_key = AssetStoragePaths.version_key(
                asset.name,
                department.name,
                version_str,
                usd_meta["usd_format"],
                variant_name=clean_variant,
            )
            await self._upload_immutable(local_usd_path, storage_key)
            uploaded_keys.append(storage_key)

            should_generate_proxy = bool(generate_proxy) and department.name == "model"
            version_entry = Version(
                department_id=department.id,
                variant_name=clean_variant,
                version_number=next_num,
                storage_key=storage_key,
                generate_proxy=should_generate_proxy,
                has_proxy=False,
                usd_format=usd_meta["usd_format"],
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

            await self._upload_and_register_dependencies(
                asset_name=asset.name,
                department_name=department.name,
                version_id=version_entry.id,
                version_str=version_str,
                dependencies=sanitized_deps,
                uploaded_keys=uploaded_keys,
                variant_name=clean_variant,
            )
            await self._index_layer_dependency_edges(
                source_asset=asset,
                source_storage_key=storage_key,
                local_usd_path=local_usd_path,
                source_version_id=version_entry.id,
                source_master_version=None,
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            await self._compensate_storage(uploaded_keys)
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
        variant_name: str = "default",
    ) -> AssetDependency:
        """Attach an immutable external dependency (texture, UDIM, sub-layer) to a version."""
        version = await self.repo.get_version_by_asset_and_department(
            asset.id, department.id, version_number, variant_name=variant_name
        )
        if not version:
            raise VersionsNotFoundError(
                asset.name, department.name, version_number, variant_name=variant_name
            )

        clean_rel = sanitize_relative_path(relative_path)
        dep_storage_key = AssetStoragePaths.dependency_key(
            asset.name,
            department.name,
            f"v{version_number:03d}",
            clean_rel,
            variant_name=variant_name,
        )
        checksum = await asyncio.to_thread(UsdCore.compute_sha256, local_path)
        await self._upload_immutable(local_path, dep_storage_key)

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
            await self._compensate_storage([dep_storage_key])
            raise

    # ------------------------------------------------------------------
    # Dailies Reviews
    # ------------------------------------------------------------------

    async def add_review_to_version(
        self,
        asset: Asset,
        department: Department,
        version_number: int,
        status: str,
        reviewer: str | None = None,
        review_comment: str | None = None,
        variant_name: str = "default",
    ) -> Version:
        """Append an immutable dailies review entry and trigger master build on approval."""
        version = await self.repo.get_version_by_asset_and_department(
            asset.id, department.id, version_number, variant_name=variant_name
        )
        if not version:
            raise VersionsNotFoundError(
                asset.name, department.name, version_number, variant_name=variant_name
            )

        if not self._can_review_change_status(version.review_status, status):
            raise ReviewStatusChangeNotAllowedError(version.review_status, status)

        self.session.add(
            Review(
                status=status,
                reviewer=reviewer,
                comment=review_comment,
                version_id=version.id,
            )
        )
        version.review_status = status

        await self.session.commit()
        updated_version = await self.repo.get_version_with_review(version.id)

        if status == "Approved":
            await self._enqueue_master_build(asset.id)

        return updated_version

    @staticmethod
    def _can_review_change_status(old_status: str, new_status: str) -> bool:
        return new_status in _ALLOWED_REVIEW_TRANSITIONS.get(old_status, set())

    # ------------------------------------------------------------------
    # Resolution & Master Assembly
    # ------------------------------------------------------------------

    async def resolve_asset(self, asset: Asset, download_dir: str) -> str:
        """Package the latest MasterAssembly and its dependencies into a self-contained USDZ."""
        staging_dir = Path(download_dir) / f"resolve_{asset.id}_{uuid.uuid4().hex}"
        staging_dir.mkdir(parents=True, exist_ok=True)
        usdz_dest_path = Path(download_dir) / f"{asset.name}_{uuid.uuid4().hex}.usdz"

        try:
            _, local_master_path, rel_paths = await self._stage_latest_master(
                asset, staging_dir
            )
            component_keys = await self._download_master_components(
                asset.name, rel_paths, staging_dir
            )
            await self._download_component_dependencies(
                asset.name, component_keys, staging_dir
            )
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
        with tempfile.TemporaryDirectory() as tmp_dir:
            latest_master, _, rel_paths = await self._stage_latest_master(
                asset, Path(tmp_dir)
            )

        component_keys = [
            AssetStoragePaths.from_relative_component(asset.name, rel_path)
            for rel_path in rel_paths
        ]
        component_items = await self._build_component_manifest(
            rel_paths, component_keys
        )
        dep_items = await self._build_dependency_manifest(component_keys)
        master_url = await asyncio.to_thread(
            self.storage.generate_presigned_url,
            latest_master.storage_key,
            settings.PRESIGNED_URL_EXPIRY_SECONDS,
        )
        preview_url = (
            await asyncio.to_thread(
                self.storage.generate_presigned_url,
                latest_master.preview_storage_key,
                settings.PRESIGNED_URL_EXPIRY_SECONDS,
            )
            if latest_master.preview_storage_key
            else None
        )

        return {
            "asset_id": asset.id,
            "asset_name": asset.name,
            "master_version": latest_master.version_number,
            "master_storage_key": latest_master.storage_key,
            "master_url": master_url,
            "master_checksum_sha256": latest_master.checksum_sha256,
            "preview_storage_key": latest_master.preview_storage_key,
            "preview_url": preview_url,
            "components": component_items,
            "dependencies": dep_items,
            "variants_manifest": getattr(latest_master, "variants_manifest", None) or {},
        }

    async def resolve_preview(self, asset: Asset, download_dir: str) -> str:
        """Download the latest rendered turntable GIF preview for an asset."""
        latest_master = await self.repo.get_latest_master_assembly(asset.id)
        if not latest_master:
            raise MasterFileNotFoundError(settings.MASTER_DEPENDENCIES)
        if not latest_master.preview_storage_key:
            raise PreviewNotFoundError(asset.name)

        dest_path = Path(download_dir) / f"{asset.name}_{uuid.uuid4().hex}_preview.gif"
        await self._download_required(latest_master.preview_storage_key, dest_path)
        return str(dest_path)

    async def build_master_usd(self, asset_id: int) -> str | None:
        """Build an immutable MasterAssembly with VariantSets, proxies, extentsHint, and preview GIF."""
        if not await self.repo.exists_asset_with_departments(
            asset_id, settings.MASTER_DEPENDENCIES, approved_only=True
        ):
            return None

        await self.session.execute(
            select(Asset.id).where(Asset.id == asset_id).with_for_update()
        )
        asset = await self.repo.get_asset_by_id(asset_id)
        if not asset:
            return None

        variant_versions = await self.repo.get_latest_component_variants_by_asset(
            asset_id, approved_only=True
        )
        if not all(dep in variant_versions for dep in settings.MASTER_DEPENDENCIES):
            return None

        default_variant = settings.DEFAULT_VARIANT_NAME
        component_versions: dict[str, Version] = {}
        for dept, variants_map in variant_versions.items():
            component_versions[dept] = (
                variants_map[default_variant]
                if default_variant in variants_map
                else next(iter(variants_map.values()))
            )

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

        dept_variant_sets = settings.DEPARTMENT_VARIANT_SETS
        variant_storage_routes: dict[str, dict[str, str]] = {}
        variants_manifest: dict[str, dict[str, int]] = {}
        all_component_keys: list[str] = []

        for dept, variants_map in variant_versions.items():
            for vname, ver in variants_map.items():
                all_component_keys.append(ver.storage_key)
                if dept in dept_variant_sets:
                    variant_storage_routes.setdefault(dept, {})[vname] = ver.storage_key
                    vset_name = dept_variant_sets[dept]
                    variants_manifest.setdefault(vset_name, {})[vname] = (
                        ver.version_number
                    )

        uploaded_keys: list[str] = []
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_path = Path(tmp_dir)
                asset_prefix = AssetStoragePaths.asset_prefix(asset.name)

                # Stage all approved variant and non-variant layers locally before master
                # assembly so ComputeExtentsHint measures exact bounds across every variant.
                for storage_key in all_component_keys:
                    rel_key = (
                        storage_key[len(asset_prefix) :]
                        if storage_key.startswith(asset_prefix)
                        else os.path.basename(storage_key)
                    )
                    await self._download_required(storage_key, tmp_path / rel_key)

                await self._download_component_dependencies(
                    asset.name, all_component_keys, tmp_path
                )

                proxy_components = await self._ensure_variant_proxies(
                    asset_name=asset.name,
                    model_variants=variant_versions.get("model", {}),
                    staging_dir=tmp_path,
                    uploaded_keys=uploaded_keys,
                )

                master_path = await asyncio.to_thread(
                    UsdCore.create_master,
                    asset.name,
                    storage_routes,
                    tmp_dir,
                    master_ver_str,
                    base_component.up_axis,
                    base_component.meters_per_unit,
                    variant_storage_routes,
                    proxy_components,
                )
                master_checksum = await asyncio.to_thread(
                    UsdCore.compute_sha256, master_path
                )
                object_key = AssetStoragePaths.master_key(
                    asset.name, os.path.basename(master_path)
                )
                await self._upload_immutable(master_path, object_key)
                uploaded_keys.append(object_key)

                preview_key = await self._render_and_upload_master_preview(
                    asset_name=asset.name,
                    master_ver_str=master_ver_str,
                    master_path=master_path,
                    storage_routes=storage_routes,
                    staging_dir=tmp_path,
                    uploaded_keys=uploaded_keys,
                    already_staged=True,
                )
                await self._index_layer_dependency_edges(
                    source_asset=asset,
                    source_storage_key=object_key,
                    local_usd_path=master_path,
                    source_version_id=None,
                    source_master_version=next_master_num,
                )

            self.session.add(
                MasterAssembly(
                    asset_id=asset.id,
                    version_number=next_master_num,
                    storage_key=object_key,
                    preview_storage_key=preview_key,
                    checksum_sha256=master_checksum,
                    component_versions=version_snapshot,
                    variants_manifest=variants_manifest,
                )
            )
            await self.session.commit()
            return object_key
        except Exception:
            await self.session.rollback()
            await self._compensate_storage(uploaded_keys)
            raise

    # ------------------------------------------------------------------
    # Dependency Graph Analysis & Impact Tracking
    # ------------------------------------------------------------------

    async def analyze_asset_dependencies(
        self,
        asset: Asset,
        department_name: str | None = None,
        version_number: int | None = None,
        include_tree: bool = True,
    ) -> dict[str, Any]:
        """Stage a MasterAssembly or Version tolerantly and analyze its USD dependency graph."""
        if (department_name is None) != (version_number is None):
            raise ValueError(
                "Both department_name and version_number must be provided together."
            )

        normalized_dept = (
            department_name.strip().lower() if department_name is not None else None
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            staging_dir = Path(tmp_dir)
            missing_display_paths: set[str] = set()
            master_ver: int | None = None

            if normalized_dept is not None and version_number is not None:
                department = await self.get_department(normalized_dept, asset.id)
                version = await self.repo.get_version_by_asset_and_department(
                    asset.id, department.id, version_number
                )
                if not version:
                    raise VersionsNotFoundError(
                        asset.name, department.name, version_number
                    )
                root_storage_key = version.storage_key
                root_local = (
                    staging_dir
                    / department.name
                    / os.path.basename(version.storage_key)
                )
                await self._download_required(version.storage_key, root_local)

                for dep in version.dependencies:
                    dep_dest = staging_dir / department.name / dep.relative_path
                    if not await self._download_optional(dep.storage_key, dep_dest):
                        missing_display_paths.add(
                            f"./{department.name}/{dep.relative_path}"
                        )
            else:
                latest_master = await self.repo.get_latest_master_assembly(asset.id)
                if not latest_master:
                    raise MasterFileNotFoundError(settings.MASTER_DEPENDENCIES)
                master_ver = latest_master.version_number
                root_storage_key = latest_master.storage_key
                root_local = staging_dir / os.path.basename(latest_master.storage_key)
                await self._download_required(latest_master.storage_key, root_local)

                rel_paths = await asyncio.to_thread(
                    UsdCore.extract_master_dependencies, str(root_local)
                )
                component_keys: list[str] = []
                for rel_path in rel_paths:
                    clean_rel = rel_path.removeprefix("./")
                    storage_key = AssetStoragePaths.from_relative_component(
                        asset.name, rel_path
                    )
                    if await self._download_optional(
                        storage_key, staging_dir / clean_rel
                    ):
                        component_keys.append(storage_key)
                    else:
                        missing_display_paths.add(f"./{clean_rel}")

                ext_deps = await self.repo.get_dependencies_by_storage_keys(
                    component_keys
                )
                for dep in ext_deps:
                    rel_stage_path = AssetStoragePaths.staging_dependency_path(
                        asset.name, dep.storage_key, dep.relative_path
                    )
                    dep_dest = staging_dir / rel_stage_path
                    if not await self._download_optional(dep.storage_key, dep_dest):
                        missing_display_paths.add(f"./{rel_stage_path}")

            analysis = await asyncio.to_thread(
                UsdCore.analyze_dependencies,
                str(root_local),
                str(staging_dir),
                missing_display_paths,
                include_tree,
            )

        impact = await self.calculate_asset_impact(
            asset=asset,
            department_name=normalized_dept,
            version_number=version_number,
        )

        return {
            "asset_id": asset.id,
            "asset_name": asset.name,
            "root_storage_key": root_storage_key,
            "root_label": analysis["root_label"],
            "master_version": master_ver,
            "department": normalized_dept,
            "version_number": version_number,
            "summary": {
                "total_layers": len(analysis["layers"]),
                "total_assets": len(analysis["assets"]),
                "total_edges": len(analysis["edges"]),
                "broken_count": len(analysis["broken_paths"]),
                "has_cycles": analysis["has_cycles"],
                "affected_assets_count": len(impact["affected_assets"]),
                "affected_scenes_count": len(impact["affected_scenes"]),
            },
            "layers": analysis["layers"],
            "assets": analysis["assets"],
            "broken_paths": analysis["broken_paths"],
            "edges": analysis["edges"],
            "tree": analysis["tree"],
            "impact": impact,
        }

    async def calculate_asset_impact(
        self,
        asset: Asset,
        department_name: str | None = None,
        version_number: int | None = None,
    ) -> dict[str, Any]:
        """Calculate affected internal MasterAssemblies and downstream assets/scenes."""
        normalized_dept = (
            department_name.strip().lower() if department_name is not None else None
        )
        affected_masters: list[int] = []
        if normalized_dept is not None and version_number is not None:
            affected_masters = await self.repo.get_master_versions_using_component(
                asset.id, normalized_dept, version_number
            )

        impacted = await self.repo.get_reverse_impacted_assets(asset.id)
        affected_scenes = [
            item
            for item in impacted
            if item["asset_type"].lower() in _SCENE_ASSET_TYPES
        ]
        return {
            "target_asset_id": asset.id,
            "target_asset_name": asset.name,
            "target_department": normalized_dept,
            "target_version": version_number,
            "affected_masters": affected_masters,
            "affected_assets": impacted,
            "affected_scenes": affected_scenes,
        }

    # ------------------------------------------------------------------
    # Version Diff & Side-by-Side Comparison
    # ------------------------------------------------------------------

    async def diff_asset_versions(
        self,
        asset: Asset,
        v1: int,
        v2: int,
        department_name: str | None = None,
        include_tree: bool = True,
        include_image: bool = True,
        variants: str | dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Compare two USD versions (masters or department layers) and build a side-by-side image."""
        normalized_dept = (
            department_name.strip().lower() if department_name is not None else None
        )
        parsed_variants = _parse_variant_selections(variants)
        variants_slug = _format_variants_slug(parsed_variants)
        v1_obj, v2_obj, diff_image_key = await self._resolve_diff_targets(
            asset, v1, v2, normalized_dept, variants_slug=variants_slug
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            root_tmp = Path(tmp_dir)
            v1_stage_dir = root_tmp / "v1"
            v2_stage_dir = root_tmp / "v2"

            if normalized_dept is None:
                v1_local = await self._stage_master_version_for_diff(
                    asset, v1_obj, v1_stage_dir
                )
                v2_local = await self._stage_master_version_for_diff(
                    asset, v2_obj, v2_stage_dir
                )
            else:
                v1_local = await self._stage_department_version_for_diff(
                    v1_obj, normalized_dept, v1_stage_dir
                )
                v2_local = await self._stage_department_version_for_diff(
                    v2_obj, normalized_dept, v2_stage_dir
                )

            diff_data = await asyncio.to_thread(
                UsdCore.diff_stages,
                str(v1_local),
                str(v2_local),
                include_tree,
                parsed_variants,
            )

            if include_image:
                v1_render_path = v1_local
                v2_render_path = v2_local
                if parsed_variants and normalized_dept is None:
                    v1_render_path = root_tmp / "v1_variant_render.usda"
                    v2_render_path = root_tmp / "v2_variant_render.usda"
                    await asyncio.to_thread(
                        UsdCore.create_variant_override_layer,
                        str(v1_local),
                        str(v1_render_path),
                        parsed_variants,
                    )
                    await asyncio.to_thread(
                        UsdCore.create_variant_override_layer,
                        str(v2_local),
                        str(v2_render_path),
                        parsed_variants,
                    )

                side_by_side = await self._build_side_by_side_image(
                    asset=asset,
                    v1=v1,
                    v2=v2,
                    v1_obj=v1_obj,
                    v2_obj=v2_obj,
                    v1_local_usd=v1_render_path,
                    v2_local_usd=v2_render_path,
                    diff_image_key=diff_image_key,
                    diff_data=diff_data,
                    work_dir=root_tmp / "img",
                    department_name=normalized_dept,
                    skip_preview_frames=bool(parsed_variants),
                )
            else:
                side_by_side = {
                    "available": False,
                    "storage_key": None,
                    "url": None,
                    "format": "png",
                    "source": "unavailable",
                    "width": None,
                    "height": None,
                    "unavailable_reason": "Image generation was skipped (include_image=false).",
                }

        return {
            "asset_id": asset.id,
            "asset_name": asset.name,
            "department": normalized_dept,
            "variants": parsed_variants,
            "v1": v1,
            "v2": v2,
            "v1_storage_key": v1_obj.storage_key,
            "v2_storage_key": v2_obj.storage_key,
            "geometry": diff_data["geometry"],
            "prim_tree": diff_data["prim_tree"],
            "materials": diff_data["materials"],
            "side_by_side_image": side_by_side,
        }

    async def resolve_diff_image(
        self,
        asset: Asset,
        v1: int,
        v2: int,
        download_dir: str,
        department_name: str | None = None,
        variants: str | dict[str, str] | None = None,
    ) -> str:
        """Return a local side-by-side comparison PNG, generating and caching it if absent."""
        normalized_dept = (
            department_name.strip().lower() if department_name is not None else None
        )
        parsed_variants = _parse_variant_selections(variants)
        variants_slug = _format_variants_slug(parsed_variants)
        _, _, diff_image_key = await self._resolve_diff_targets(
            asset, v1, v2, normalized_dept, variants_slug=variants_slug
        )
        dest_path = (
            Path(download_dir)
            / f"{asset.name}_diff_v{v1:03d}_vs_v{v2:03d}_{uuid.uuid4().hex}.png"
        )

        if await asyncio.to_thread(self.storage.file_exists, diff_image_key):
            await self._download_required(diff_image_key, dest_path)
            return str(dest_path)

        result = await self.diff_asset_versions(
            asset=asset,
            v1=v1,
            v2=v2,
            department_name=normalized_dept,
            include_tree=False,
            include_image=True,
            variants=parsed_variants,
        )
        image_info = result["side_by_side_image"]
        if not image_info["available"] or not image_info["storage_key"]:
            raise DiffImageNotFoundError(asset.name, v1, v2)

        await self._download_required(image_info["storage_key"], dest_path)
        return str(dest_path)

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    async def _lock_department_row(self, department_id: int) -> None:
        await self.session.execute(
            select(Department.id)
            .where(Department.id == department_id)
            .with_for_update()
        )

    async def _next_version_number(
        self, asset_id: int, department_id: int, variant_name: str = "default"
    ) -> int:
        latest = await self.repo.get_latest_version(
            asset_id, department_id, variant_name=variant_name
        )
        return (latest.version_number + 1) if latest else 1

    async def _upload_immutable(self, local_path: str, storage_key: str) -> None:
        if await asyncio.to_thread(self.storage.file_exists, storage_key):
            raise RuntimeError(
                f"Non-destructive storage guard: object '{storage_key}' already exists."
            )
        await asyncio.to_thread(self.storage.upload_file, local_path, storage_key)

    async def _download_required(self, storage_key: str, dest_path: Path) -> None:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            await asyncio.to_thread(
                self.storage.download_file, storage_key, str(dest_path)
            )
        except FileNotFoundError as exc:
            raise StorageFileNotFoundError(storage_key) from exc

    async def _download_optional(self, storage_key: str, dest_path: Path) -> bool:
        """Download a storage object without aborting when it is missing."""
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            await asyncio.to_thread(
                self.storage.download_file, storage_key, str(dest_path)
            )
            return True
        except FileNotFoundError:
            return False

    async def _index_layer_dependency_edges(
        self,
        source_asset: Asset,
        source_storage_key: str,
        local_usd_path: str,
        source_version_id: int | None,
        source_master_version: int | None,
    ) -> None:
        """Persist deduplicated cross-asset and component edges for reverse impact queries."""
        raw_arcs = await asyncio.to_thread(
            UsdCore.extract_layer_reference_edges, local_usd_path
        )
        if not raw_arcs:
            return

        referenced_names: list[str] = []
        parsed_arcs: list[tuple[dict[str, Any], str | None]] = []
        for arc in raw_arcs:
            target_name = AssetStoragePaths.parse_referenced_asset_name(
                arc["authored_path"],
                source_asset.name,
                source_storage_key=source_storage_key,
            )
            parsed_arcs.append((arc, target_name))
            if target_name and target_name != source_asset.name:
                referenced_names.append(target_name)

        target_assets_map = await self.repo.get_assets_by_names(referenced_names)
        seen_keys: set[tuple[str, str, str, str | None]] = set()
        edge_rows: list[AssetDependencyEdge] = []

        for arc, target_name in parsed_arcs:
            dedup_key = (
                source_storage_key,
                arc["authored_path"],
                arc["arc_type"],
                arc["prim_path"],
            )
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            target_asset_id: int | None = None
            target_storage_key: str | None = None
            is_resolved = True

            if target_name == source_asset.name:
                target_asset_id = source_asset.id
            elif target_name:
                target_asset = target_assets_map.get(target_name)
                if target_asset:
                    target_asset_id = target_asset.id
                else:
                    is_resolved = False
            elif arc["authored_path"].startswith("./") and source_master_version:
                target_asset_id = source_asset.id
                target_storage_key = AssetStoragePaths.from_relative_component(
                    source_asset.name, arc["authored_path"]
                )
            else:
                # Local texture/internal asset path; not a cross-asset link.
                continue

            edge_rows.append(
                AssetDependencyEdge(
                    source_asset_id=source_asset.id,
                    source_master_version=source_master_version,
                    source_version_id=source_version_id,
                    source_storage_key=source_storage_key,
                    target_asset_id=target_asset_id,
                    target_storage_key=target_storage_key,
                    authored_path=arc["authored_path"],
                    arc_type=arc["arc_type"],
                    prim_path=arc["prim_path"],
                    is_resolved=is_resolved,
                )
            )

        await self.repo.add_dependency_edges(edge_rows)

    async def _compensate_storage(self, keys: Sequence[str]) -> None:
        for key in keys:
            try:
                await asyncio.to_thread(self.storage.delete_file, key)
            except Exception as cleanup_exc:
                logger.error(
                    "Failed to compensate uploaded storage object '%s': %s",
                    key,
                    cleanup_exc,
                )

    async def _upload_and_register_dependencies(
        self,
        asset_name: str,
        department_name: str,
        version_id: int,
        version_str: str,
        dependencies: list[tuple[str, str, int]],
        uploaded_keys: list[str],
        variant_name: str = "default",
    ) -> None:
        for rel_path, dep_local_path, size_bytes in dependencies:
            dep_checksum = await asyncio.to_thread(
                UsdCore.compute_sha256, dep_local_path
            )
            dep_key = AssetStoragePaths.dependency_key(
                asset_name,
                department_name,
                version_str,
                rel_path,
                variant_name=variant_name,
            )
            await self._upload_immutable(dep_local_path, dep_key)
            uploaded_keys.append(dep_key)

            await self.repo.add_dependency(
                version_id=version_id,
                relative_path=rel_path,
                storage_key=dep_key,
                checksum_sha256=dep_checksum,
                size_bytes=size_bytes,
            )

    async def _ensure_variant_proxies(
        self,
        asset_name: str,
        model_variants: dict[str, Version],
        staging_dir: Path,
        uploaded_keys: list[str],
    ) -> dict[str, str]:
        """Generate missing .usdc proxies for approved model variants and download existing ones."""
        asset_prefix = AssetStoragePaths.asset_prefix(asset_name)
        proxy_components: dict[str, str] = {}

        for variant_name, ver in model_variants.items():
            ver_str = f"v{ver.version_number:03d}"
            proxy_key = AssetStoragePaths.proxy_key(asset_name, variant_name, ver_str)
            proxy_rel = (
                proxy_key[len(asset_prefix) :]
                if proxy_key.startswith(asset_prefix)
                else os.path.basename(proxy_key)
            )
            local_proxy_path = staging_dir / proxy_rel

            if ver.has_proxy:
                if await self._download_optional(proxy_key, local_proxy_path):
                    proxy_components[variant_name] = proxy_key
                continue

            if (
                not settings.PROXY_ENABLED
                or not getattr(ver, "generate_proxy", True)
                or not self.proxy_generator
            ):
                continue

            model_rel = (
                ver.storage_key[len(asset_prefix) :]
                if ver.storage_key.startswith(asset_prefix)
                else os.path.basename(ver.storage_key)
            )
            local_model_path = staging_dir / model_rel
            try:
                await asyncio.to_thread(
                    self.proxy_generator.generate_proxy,
                    str(local_model_path),
                    str(local_proxy_path),
                    settings.PROXY_DECIMATE_RATIO,
                )
                await self._upload_immutable(str(local_proxy_path), proxy_key)
                uploaded_keys.append(proxy_key)
                ver.has_proxy = True
                proxy_components[variant_name] = proxy_key
            except Exception as exc:
                logger.warning(
                    "Failed to generate proxy for '%s' model variant '%s' (%s): %s",
                    asset_name,
                    variant_name,
                    ver_str,
                    exc,
                )

        return proxy_components

    async def _enqueue_master_build(self, asset_id: int) -> None:
        try:
            await asyncio.to_thread(
                worker_app.send_task, "tasks.build_master", args=[asset_id]
            )
        except Exception as exc:
            logger.warning(
                "Review approved for asset_id=%s, but failed to enqueue build_master: %s",
                asset_id,
                exc,
            )

    async def _stage_latest_master(
        self, asset: Asset, staging_dir: Path
    ) -> tuple[MasterAssembly, Path, list[str]]:
        latest_master = await self.repo.get_latest_master_assembly(asset.id)
        if not latest_master:
            raise MasterFileNotFoundError(settings.MASTER_DEPENDENCIES)

        local_master_path = staging_dir / os.path.basename(latest_master.storage_key)
        await self._download_required(latest_master.storage_key, local_master_path)
        rel_paths = await asyncio.to_thread(
            UsdCore.extract_master_dependencies, str(local_master_path)
        )
        return latest_master, local_master_path, rel_paths

    async def _download_master_components(
        self, asset_name: str, rel_paths: list[str], staging_dir: Path
    ) -> list[str]:
        component_keys: list[str] = []
        for rel_path in rel_paths:
            clean_rel = rel_path.removeprefix("./")
            storage_key = AssetStoragePaths.from_relative_component(
                asset_name, rel_path
            )
            component_keys.append(storage_key)
            await self._download_required(storage_key, staging_dir / clean_rel)
        return component_keys

    async def _render_and_upload_master_preview(
        self,
        asset_name: str,
        master_ver_str: str,
        master_path: str,
        storage_routes: dict[str, str],
        staging_dir: Path,
        uploaded_keys: list[str],
        already_staged: bool = False,
    ) -> str | None:
        if not self.preview_renderer or not settings.PREVIEW_ENABLED:
            return None

        try:
            if not already_staged:
                asset_prefix = AssetStoragePaths.asset_prefix(asset_name)
                component_keys: list[str] = []
                for storage_key in storage_routes.values():
                    rel_key = (
                        storage_key[len(asset_prefix) :]
                        if storage_key.startswith(asset_prefix)
                        else os.path.basename(storage_key)
                    )
                    await self._download_required(storage_key, staging_dir / rel_key)
                    component_keys.append(storage_key)

                await self._download_component_dependencies(
                    asset_name, component_keys, staging_dir
                )

            preview_gif_path = (
                staging_dir / f"{asset_name}_master_{master_ver_str}_preview.gif"
            )
            await asyncio.to_thread(
                self.preview_renderer.render_turntable,
                master_path,
                str(preview_gif_path),
            )

            preview_key = AssetStoragePaths.master_preview_key(
                asset_name, master_ver_str
            )
            await self._upload_immutable(str(preview_gif_path), preview_key)
            uploaded_keys.append(preview_key)
            return preview_key
        except Exception as exc:
            if settings.PREVIEW_STRICT:
                raise
            logger.warning(
                "Master '%s' (%s) built without preview due to render error: %s",
                asset_name,
                master_ver_str,
                exc,
            )
            return None

    async def _resolve_diff_targets(
        self,
        asset: Asset,
        v1: int,
        v2: int,
        department_name: str | None,
        variants_slug: str | None = None,
    ) -> tuple[Any, Any, str]:
        v1_str = f"v{v1:03d}"
        v2_str = f"v{v2:03d}"
        if department_name is None:
            v1_obj = await self.repo.get_master_assembly_by_version(asset.id, v1)
            if not v1_obj:
                raise MasterFileNotFoundError(version_number=v1)
            v2_obj = await self.repo.get_master_assembly_by_version(asset.id, v2)
            if not v2_obj:
                raise MasterFileNotFoundError(version_number=v2)
            diff_key = AssetStoragePaths.master_diff_image_key(
                asset.name, v1_str, v2_str, variants_slug=variants_slug
            )
            return v1_obj, v2_obj, diff_key

        department = await self.get_department(department_name, asset.id)
        v1_obj = await self.repo.get_version_by_asset_and_department(
            asset.id, department.id, v1
        )
        if not v1_obj:
            raise VersionsNotFoundError(asset.name, department.name, v1)
        v2_obj = await self.repo.get_version_by_asset_and_department(
            asset.id, department.id, v2
        )
        if not v2_obj:
            raise VersionsNotFoundError(asset.name, department.name, v2)
        diff_key = AssetStoragePaths.version_diff_image_key(
            asset.name, department.name, v1_str, v2_str, variants_slug=variants_slug
        )
        return v1_obj, v2_obj, diff_key

    async def _stage_master_version_for_diff(
        self, asset: Asset, master: MasterAssembly, staging_dir: Path
    ) -> Path:
        root_local = staging_dir / os.path.basename(master.storage_key)
        await self._download_required(master.storage_key, root_local)
        rel_paths = await asyncio.to_thread(
            UsdCore.extract_master_dependencies, str(root_local)
        )
        component_keys: list[str] = []
        for rel_path in rel_paths:
            clean_rel = rel_path.removeprefix("./")
            storage_key = AssetStoragePaths.from_relative_component(
                asset.name, rel_path
            )
            if await self._download_optional(storage_key, staging_dir / clean_rel):
                component_keys.append(storage_key)

        ext_deps = await self.repo.get_dependencies_by_storage_keys(component_keys)
        for dep in ext_deps:
            rel_stage_path = AssetStoragePaths.staging_dependency_path(
                asset.name, dep.storage_key, dep.relative_path
            )
            await self._download_optional(
                dep.storage_key, staging_dir / rel_stage_path
            )
        return root_local

    async def _stage_department_version_for_diff(
        self, version: Version, department_name: str, staging_dir: Path
    ) -> Path:
        root_local = (
            staging_dir / department_name / os.path.basename(version.storage_key)
        )
        await self._download_required(version.storage_key, root_local)
        for dep in version.dependencies:
            await self._download_optional(
                dep.storage_key, staging_dir / department_name / dep.relative_path
            )
        return root_local

    @staticmethod
    def _format_diff_summary_banner(diff_data: dict[str, Any]) -> str:
        geom = diff_data["geometry"]
        mats = diff_data["materials"]
        verts_delta = geom["vertices_delta"]
        polys_delta = geom["polygons_delta"]
        return (
            f"Verts: {verts_delta:+d}  |  Polys: {polys_delta:+d}  |  "
            f"Prims +{len(diff_data['prim_tree']['added'])} / "
            f"-{len(diff_data['prim_tree']['removed'])}  |  "
            f"Materials +{len(mats['added'])} / -{len(mats['removed'])}"
        )

    @staticmethod
    def _read_image_dimensions(image_path: Path) -> tuple[int, int] | tuple[None, None]:
        try:
            from PIL import Image

            with Image.open(image_path) as img:
                return img.width, img.height
        except Exception:
            return None, None

    async def _obtain_version_frame(
        self,
        version_obj: Any,
        local_usd_path: Path,
        dest_dir: Path,
        tag: str,
        skip_preview_frames: bool = False,
    ) -> tuple[Path | None, str | None]:
        preview_key = getattr(version_obj, "preview_storage_key", None)
        if preview_key and not skip_preview_frames:
            gif_dest = dest_dir / f"{tag}_preview.gif"
            if await self._download_optional(preview_key, gif_dest):
                return gif_dest, "preview_frames"

        render_still = getattr(self.preview_renderer, "render_still", None)
        if callable(render_still) and settings.PREVIEW_ENABLED:
            png_dest = dest_dir / f"{tag}_still.png"
            try:
                await asyncio.to_thread(
                    render_still, str(local_usd_path), str(png_dest)
                )
                return png_dest, "rendered"
            except Exception as exc:
                logger.warning(
                    "Failed to render still frame for diff '%s': %s",
                    local_usd_path.name,
                    exc,
                )

        return None, None

    async def _build_side_by_side_image(
        self,
        asset: Asset,
        v1: int,
        v2: int,
        v1_obj: Any,
        v2_obj: Any,
        v1_local_usd: Path,
        v2_local_usd: Path,
        diff_image_key: str,
        diff_data: dict[str, Any],
        work_dir: Path,
        department_name: str | None,
        skip_preview_frames: bool = False,
    ) -> dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        expires_in = settings.PRESIGNED_URL_EXPIRY_SECONDS

        if await asyncio.to_thread(self.storage.file_exists, diff_image_key):
            cached_path = work_dir / "cached_diff.png"
            width, height = None, None
            if await self._download_optional(diff_image_key, cached_path):
                width, height = await asyncio.to_thread(
                    self._read_image_dimensions, cached_path
                )
            url = await asyncio.to_thread(
                self.storage.generate_presigned_url, diff_image_key, expires_in
            )
            return {
                "available": True,
                "storage_key": diff_image_key,
                "url": url,
                "format": "png",
                "source": "cached",
                "width": width,
                "height": height,
                "unavailable_reason": None,
            }

        frame_v1, src_v1 = await self._obtain_version_frame(
            v1_obj,
            v1_local_usd,
            work_dir,
            "v1",
            skip_preview_frames=skip_preview_frames,
        )
        frame_v2, src_v2 = await self._obtain_version_frame(
            v2_obj,
            v2_local_usd,
            work_dir,
            "v2",
            skip_preview_frames=skip_preview_frames,
        )
        if not frame_v1 or not frame_v2:
            missing_tags = []
            if not frame_v1:
                missing_tags.append(f"v{v1:03d}")
            if not frame_v2:
                missing_tags.append(f"v{v2:03d}")
            return {
                "available": False,
                "storage_key": None,
                "url": None,
                "format": "png",
                "source": "unavailable",
                "width": None,
                "height": None,
                "unavailable_reason": (
                    f"No preview frames could be loaded or rendered for: "
                    f"{', '.join(missing_tags)}."
                ),
            }

        scope_label = f"{asset.name} ({department_name})" if department_name else asset.name
        output_png = work_dir / f"{asset.name}_v{v1:03d}_vs_v{v2:03d}.png"
        try:
            width, height = await asyncio.to_thread(
                compose_side_by_side_image,
                frame_v1,
                frame_v2,
                output_png,
                f"{scope_label} | v{v1:03d}",
                f"{scope_label} | v{v2:03d}",
                self._format_diff_summary_banner(diff_data),
            )
            await asyncio.to_thread(
                self.storage.upload_file, str(output_png), diff_image_key
            )
            url = await asyncio.to_thread(
                self.storage.generate_presigned_url, diff_image_key, expires_in
            )
            source = (
                "preview_frames"
                if src_v1 == "preview_frames" and src_v2 == "preview_frames"
                else "rendered"
            )
            return {
                "available": True,
                "storage_key": diff_image_key,
                "url": url,
                "format": "png",
                "source": source,
                "width": width,
                "height": height,
                "unavailable_reason": None,
            }
        except Exception as exc:
            logger.warning(
                "Failed to compose or upload side-by-side diff image for '%s' (v%03d vs v%03d): %s",
                asset.name,
                v1,
                v2,
                exc,
            )
            return {
                "available": False,
                "storage_key": None,
                "url": None,
                "format": "png",
                "source": "unavailable",
                "width": None,
                "height": None,
                "unavailable_reason": f"Failed to generate comparison image: {exc}",
            }

    async def _download_component_dependencies(
        self, asset_name: str, component_keys: list[str], staging_dir: Path
    ) -> None:
        ext_deps = await self.repo.get_dependencies_by_storage_keys(component_keys)
        for dep in ext_deps:
            rel_stage_path = AssetStoragePaths.staging_dependency_path(
                asset_name, dep.storage_key, dep.relative_path
            )
            await self._download_required(dep.storage_key, staging_dir / rel_stage_path)

    async def _build_component_manifest(
        self, rel_paths: list[str], component_keys: list[str]
    ) -> list[dict[str, Any]]:
        checksums = await self.repo.get_checksums_by_storage_keys(component_keys)
        expires_in = settings.PRESIGNED_URL_EXPIRY_SECONDS
        items: list[dict[str, Any]] = []
        for rel_path, storage_key in zip(rel_paths, component_keys):
            url = await asyncio.to_thread(
                self.storage.generate_presigned_url, storage_key, expires_in
            )
            items.append(
                {
                    "relative_path": rel_path,
                    "storage_key": storage_key,
                    "url": url,
                    "checksum_sha256": checksums.get(storage_key),
                }
            )
        return items

    async def _build_dependency_manifest(
        self, component_keys: list[str]
    ) -> list[dict[str, Any]]:
        ext_deps = await self.repo.get_dependencies_by_storage_keys(component_keys)
        expires_in = settings.PRESIGNED_URL_EXPIRY_SECONDS
        items: list[dict[str, Any]] = []
        for dep in ext_deps:
            dep_url = await asyncio.to_thread(
                self.storage.generate_presigned_url, dep.storage_key, expires_in
            )
            items.append(
                {
                    "relative_path": dep.relative_path,
                    "storage_key": dep.storage_key,
                    "url": dep_url,
                    "checksum_sha256": dep.checksum_sha256,
                }
            )
        return items
