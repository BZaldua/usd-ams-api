import asyncio
import os
import shutil
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Path as ApiPath,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from config.settings import settings
from src.api.schemas import (
    AssetCreate,
    AssetDependencyGraphResponse,
    AssetDependencyResponse,
    AssetDiffResponse,
    AssetResolveManifestResponse,
    AssetResponse,
    AssetsListResponse,
    AssetTypesListResponse,
    DepartmentsResponse,
    ImpactSummaryResponse,
    VersionResponse,
    VersionsListResponse,
)
from src.dependencies import get_usd_ams
from src.exceptions import FileTooLargeError, UnsupportedFileExtensionError
from src.manager import UsdAMS
from src.storage.paths import sanitize_relative_path

router = APIRouter(prefix="/api/v1", tags=["AMS - API"])

DepartmentPathParam = Annotated[
    str,
    ApiPath(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_]+$"),
]

_VARIANT_PATTERN = r"^[a-zA-Z0-9_]+$"


def _remove_file_if_exists(file_path: str) -> None:
    if os.path.exists(file_path):
        os.remove(file_path)


def _extract_usd_extension(filename: str | None) -> str:
    raw_name = Path(filename).name if filename else ""
    ext = raw_name.rsplit(".", 1)[-1].lower() if "." in raw_name else ""
    if ext not in {"usd", "usda", "usdc"}:
        raise UnsupportedFileExtensionError(ext)
    return ext


def _validate_dependency_extension(relative_path: str) -> str:
    ext = Path(relative_path).suffix.lower()
    if ext not in settings.ALLOWED_DEPENDENCY_EXTENSIONS:
        raise UnsupportedFileExtensionError(ext.lstrip("."))
    return ext


async def _stream_upload_to_path(file: UploadFile, dest_path: Path) -> int:
    """Stream UploadFile to disk while enforcing MAX_UPLOAD_BYTES."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    total_bytes = 0
    chunk_size = 1024 * 1024
    with dest_path.open("wb") as buffer:
        while chunk := await file.read(chunk_size):
            total_bytes += len(chunk)
            if total_bytes > settings.MAX_UPLOAD_BYTES:
                raise FileTooLargeError(settings.MAX_UPLOAD_BYTES)
            await asyncio.to_thread(buffer.write, chunk)
    return total_bytes


async def _stage_dependency_uploads(
    dependencies: list[UploadFile],
    dependency_paths: list[str],
    staging_dir: Path,
    main_filename: str,
) -> list[tuple[str, str, int]]:
    if dependency_paths and len(dependency_paths) != len(dependencies):
        raise ValueError(
            "dependency_paths count must match the number of uploaded dependencies."
        )

    staged: list[tuple[str, str, int]] = []
    for idx, dep_file in enumerate(dependencies):
        raw_rel = dependency_paths[idx] if dependency_paths else (dep_file.filename or "")
        clean_rel = sanitize_relative_path(raw_rel)
        if clean_rel == main_filename:
            raise ValueError(
                f"Dependency path '{clean_rel}' conflicts with main payload."
            )
        _validate_dependency_extension(clean_rel)
        dep_local = staging_dir / clean_rel
        dep_size = await _stream_upload_to_path(dep_file, dep_local)
        staged.append((clean_rel, str(dep_local), dep_size))
    return staged


@router.get(
    "/assets", response_model=AssetsListResponse, status_code=status.HTTP_200_OK
)
async def get_all_assets(manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Assets."""
    return {"assets": await manager.list_assets()}


@router.get(
    "/assets/types",
    response_model=AssetTypesListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_all_asset_types(manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Asset types."""
    return {"types": await manager.list_asset_types()}


@router.get(
    "/assets/{asset_id}/departments",
    response_model=DepartmentsResponse,
    status_code=status.HTTP_200_OK,
)
async def get_all_departments(asset_id: int, manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Departments for an existing Asset."""
    await manager.get_asset(asset_id)
    return {"departments": await manager.list_departments(asset_id)}


@router.get(
    "/assets/{asset_id}/departments/{department_name}/versions",
    response_model=VersionsListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_asset_versions(
    asset_id: int,
    department_name: DepartmentPathParam,
    variant_name: str | None = Query(
        default=None, min_length=1, max_length=64, pattern=_VARIANT_PATTERN
    ),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Return list of versions of Asset - Department, optionally filtered by variant_name."""
    asset = await manager.get_asset(asset_id)
    department = await manager.get_department(department_name, asset_id)
    versions = await manager.get_versions_for_asset_and_department(
        asset, department, variant_name=variant_name
    )
    return {"versions": versions}


@router.post(
    "/assets", response_model=AssetResponse, status_code=status.HTTP_201_CREATED
)
async def create_asset(asset_data: AssetCreate, manager: UsdAMS = Depends(get_usd_ams)):
    """Create new Asset."""
    return await manager.save_asset(
        name=asset_data.name, asset_type=asset_data.asset_type
    )


@router.post(
    "/assets/{asset_id}/departments/{department_name}/publish",
    response_model=VersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def publish_usd_version(
    asset_id: int,
    department_name: DepartmentPathParam,
    author: str = Form(..., min_length=1, max_length=64),
    comment: str = Form("", max_length=256),
    variant_name: str = Form("default", min_length=1, max_length=64),
    generate_proxy: bool = Form(True),
    file: UploadFile = File(...),
    dependencies: list[UploadFile] = File(default=[]),
    dependency_paths: list[str] = Form(default=[]),
    manager: UsdAMS = Depends(get_usd_ams),
):
    import re

    clean_variant = variant_name.strip()
    if not re.fullmatch(_VARIANT_PATTERN, clean_variant):
        raise ValueError(
            f"Invalid variant_name '{variant_name}'. Only alphanumeric characters and underscores are allowed."
        )

    ext = _extract_usd_extension(file.filename)
    asset = await manager.get_asset(asset_id)

    request_staging = (
        settings.ensure_workspace_cache() / f"publish_{asset.id}_{uuid.uuid4().hex}"
    )
    request_staging.mkdir(parents=True, exist_ok=True)
    main_filename = f"payload.{ext}"
    temp_local_path = request_staging / main_filename

    try:
        await _stream_upload_to_path(file, temp_local_path)
        dep_records = await _stage_dependency_uploads(
            dependencies, dependency_paths, request_staging, main_filename
        )
        return await manager.publish_version(
            asset=asset,
            department_name=department_name,
            local_usd_path=str(temp_local_path),
            author=author.strip(),
            comment=comment.strip(),
            dependency_files=dep_records,
            variant_name=clean_variant,
            generate_proxy=generate_proxy,
        )
    finally:
        if request_staging.exists():
            shutil.rmtree(request_staging, ignore_errors=True)


@router.post(
    "/assets/{asset_id}/departments/{department_name}/versions/{version_number}/dependencies",
    response_model=AssetDependencyResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_version_dependency(
    asset_id: int,
    department_name: DepartmentPathParam,
    version_number: int,
    relative_path: str = Form(..., min_length=1, max_length=512),
    variant_name: str = Form("default", min_length=1, max_length=64),
    file: UploadFile = File(...),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Attach an external dependency (texture, UDIM, sub-layer) to a version."""
    dep_ext = _validate_dependency_extension(relative_path)
    asset = await manager.get_asset(asset_id)
    department = await manager.get_department(department_name, asset_id)

    temp_dep_path = (
        settings.ensure_workspace_cache() / f"dep_{asset.id}_{uuid.uuid4().hex}{dep_ext}"
    )

    try:
        size_bytes = await _stream_upload_to_path(file, temp_dep_path)
        return await manager.attach_dependency_to_version(
            asset=asset,
            department=department,
            version_number=version_number,
            relative_path=relative_path,
            local_path=str(temp_dep_path),
            size_bytes=size_bytes,
            variant_name=variant_name.strip(),
        )
    finally:
        _remove_file_if_exists(str(temp_dep_path))


@router.put(
    "/assets/{asset_id}/departments/{department_name}/versions/{version_number}/review",
    response_model=VersionResponse,
    status_code=status.HTTP_200_OK,
)
async def update_version_review(
    asset_id: int,
    department_name: DepartmentPathParam,
    version_number: int,
    variant_name: str = Query(
        default="default", min_length=1, max_length=64, pattern=_VARIANT_PATTERN
    ),
    reviewer: str = Form(..., min_length=1, max_length=64),
    review_comment: str = Form("", max_length=256),
    review_status: Literal["In progress", "Rejected", "Approved"] = Form(...),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Append a dailies review entry to a specific department version."""
    asset = await manager.get_asset(asset_id)
    department = await manager.get_department(department_name, asset_id)
    return await manager.add_review_to_version(
        asset,
        department,
        version_number,
        review_status,
        reviewer.strip(),
        review_comment.strip() or None,
        variant_name=variant_name,
    )


@router.get(
    "/assets/{asset_id}/resolve",
    response_class=FileResponse,
    status_code=status.HTTP_200_OK,
)
async def resolve_and_download_latest(
    asset_id: int, manager: UsdAMS = Depends(get_usd_ams)
):
    """Download latest approved master assembly packaged as a self-contained USDZ."""
    asset = await manager.get_asset(asset_id)
    cache_dir = str(settings.ensure_workspace_cache())
    resolved_local_file = await manager.resolve_asset(asset, cache_dir)

    return FileResponse(
        path=resolved_local_file,
        filename=f"{asset.name}.usdz",
        media_type="model/vnd.usdz+zip",
        background=BackgroundTask(_remove_file_if_exists, resolved_local_file),
    )


@router.get(
    "/assets/{asset_id}/resolve/manifest",
    response_model=AssetResolveManifestResponse,
    status_code=status.HTTP_200_OK,
)
async def resolve_asset_manifest(
    asset_id: int, manager: UsdAMS = Depends(get_usd_ams)
):
    """Return pre-signed URLs and SHA-256 checksums for DCC / ArResolver consumption."""
    asset = await manager.get_asset(asset_id)
    return await manager.resolve_asset_manifest(asset)


@router.get(
    "/assets/{asset_id}/preview",
    response_class=FileResponse,
    status_code=status.HTTP_200_OK,
)
async def get_asset_preview(asset_id: int, manager: UsdAMS = Depends(get_usd_ams)):
    """Download the latest turntable GIF preview generated for an asset's master."""
    asset = await manager.get_asset(asset_id)
    cache_dir = str(settings.ensure_workspace_cache())
    preview_local_file = await manager.resolve_preview(asset, cache_dir)

    return FileResponse(
        path=preview_local_file,
        filename=f"{asset.name}_preview.gif",
        media_type="image/gif",
        background=BackgroundTask(_remove_file_if_exists, preview_local_file),
    )


@router.get(
    "/assets/{asset_id}/dependencies/graph",
    response_model=AssetDependencyGraphResponse,
    status_code=status.HTTP_200_OK,
)
async def get_asset_dependency_graph(
    asset_id: int,
    department_name: str | None = Query(
        default=None, min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_]+$"
    ),
    version_number: int | None = Query(default=None, ge=1),
    include_tree: bool = Query(default=True),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Analyze a USD stage via UsdUtils.ComputeAllDependencies, broken links, and downstream impact."""
    asset = await manager.get_asset(asset_id)
    return await manager.analyze_asset_dependencies(
        asset=asset,
        department_name=department_name,
        version_number=version_number,
        include_tree=include_tree,
    )


@router.get(
    "/assets/{asset_id}/impact",
    response_model=ImpactSummaryResponse,
    status_code=status.HTTP_200_OK,
)
async def get_asset_impact(
    asset_id: int,
    department_name: str | None = Query(
        default=None, min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_]+$"
    ),
    version_number: int | None = Query(default=None, ge=1),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Return direct and transitive downstream assets and scenes impacted by updating an asset."""
    asset = await manager.get_asset(asset_id)
    return await manager.calculate_asset_impact(
        asset=asset,
        department_name=department_name,
        version_number=version_number,
    )


@router.get(
    "/assets/{asset_id}/diff",
    response_model=AssetDiffResponse,
    status_code=status.HTTP_200_OK,
)
async def diff_asset_versions(
    asset_id: int,
    v1: int = Query(..., ge=1, description="Base USD version number to compare from."),
    v2: int = Query(..., ge=1, description="Target USD version number to compare to."),
    department_name: str | None = Query(
        default=None, min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_]+$"
    ),
    variants: str | None = Query(
        default=None,
        description="Optional variant selections formatted as 'geo:damaged,shading:night'.",
    ),
    include_tree: bool = Query(default=True),
    include_image: bool = Query(default=True),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Compare two USD versions and return geometry deltas, prim-tree changes, added materials, and a side-by-side image."""
    asset = await manager.get_asset(asset_id)
    return await manager.diff_asset_versions(
        asset=asset,
        v1=v1,
        v2=v2,
        department_name=department_name,
        include_tree=include_tree,
        include_image=include_image,
        variants=variants,
    )


@router.get(
    "/assets/{asset_id}/diff/image",
    response_class=FileResponse,
    status_code=status.HTTP_200_OK,
)
async def get_asset_diff_image(
    asset_id: int,
    v1: int = Query(..., ge=1, description="Base USD version number to compare from."),
    v2: int = Query(..., ge=1, description="Target USD version number to compare to."),
    department_name: str | None = Query(
        default=None, min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_]+$"
    ),
    variants: str | None = Query(
        default=None,
        description="Optional variant selections formatted as 'geo:damaged,shading:night'.",
    ),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Download the side-by-side comparison PNG image for two USD versions."""
    asset = await manager.get_asset(asset_id)
    cache_dir = str(settings.ensure_workspace_cache())
    diff_local_file = await manager.resolve_diff_image(
        asset=asset,
        v1=v1,
        v2=v2,
        download_dir=cache_dir,
        department_name=department_name,
        variants=variants,
    )

    return FileResponse(
        path=diff_local_file,
        filename=f"{asset.name}_diff_v{v1:03d}_vs_v{v2:03d}.png",
        media_type="image/png",
        background=BackgroundTask(_remove_file_if_exists, diff_local_file),
    )
