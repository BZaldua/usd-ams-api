import asyncio
import os
import shutil
import uuid
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Path as ApiPath, UploadFile, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from config.settings import settings
from src.api.schemas import (
    AssetCreate,
    AssetDependencyResponse,
    AssetResolveManifestResponse,
    AssetResponse,
    AssetsListResponse,
    AssetTypesListResponse,
    DepartmentsResponse,
    VersionResponse,
    VersionsListResponse,
)
from src.dependencies import get_usd_ams
from src.exceptions import FileTooLargeError, UnsupportedFileExtensionError
from src.manager import UsdAMS, sanitize_relative_path

router = APIRouter(prefix="/api/v1", tags=["AMS - API"])

DepartmentPathParam = Annotated[
    str,
    ApiPath(min_length=2, max_length=32, pattern=r"^[a-zA-Z0-9_]+$"),
]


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


@router.get(
    "/assets", response_model=AssetsListResponse, status_code=status.HTTP_200_OK
)
async def get_all_assets(manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Assets."""
    assets = await manager.list_assets()
    return {"assets": assets}


@router.get(
    "/assets/types",
    response_model=AssetTypesListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_all_asset_types(manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Asset types."""
    types = await manager.list_asset_types()
    return {"types": types}


@router.get(
    "/assets/{asset_id}/departments",
    response_model=DepartmentsResponse,
    status_code=status.HTTP_200_OK,
)
async def get_all_departments(asset_id: int, manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Departments for an existing Asset."""
    await manager.get_asset(asset_id)
    departments = await manager.list_departments(asset_id)
    return {"departments": departments}


@router.get(
    "/assets/{asset_id}/departments/{department_name}/versions",
    response_model=VersionsListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_asset_versions(
    asset_id: int,
    department_name: DepartmentPathParam,
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Return list of versions of Asset - Department."""
    asset = await manager.get_asset(asset_id)
    department = await manager.get_department(department_name, asset_id)

    asset_versions = await manager.get_versions_for_asset_and_department(
        asset, department
    )
    return {"versions": asset_versions}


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
    file: UploadFile = File(...),
    dependencies: list[UploadFile] = File(default=[]),
    dependency_paths: list[str] = Form(default=[]),
    manager: UsdAMS = Depends(get_usd_ams),
):
    raw_name = Path(file.filename).name if file.filename else ""
    ext = raw_name.rsplit(".", 1)[-1].lower() if "." in raw_name else ""
    if ext not in {"usd", "usda", "usdc"}:
        raise UnsupportedFileExtensionError(ext)

    if dependency_paths and len(dependency_paths) != len(dependencies):
        raise ValueError(
            "dependency_paths count must match the number of uploaded dependencies."
        )

    asset = await manager.get_asset(asset_id)

    cache_dir = settings.ensure_workspace_cache()
    request_staging = cache_dir / f"publish_{asset.id}_{uuid.uuid4().hex}"
    request_staging.mkdir(parents=True, exist_ok=True)
    main_filename = f"payload.{ext}"
    temp_local_path = request_staging / main_filename

    try:
        await _stream_upload_to_path(file, temp_local_path)

        dep_records: list[tuple[str, str, int]] = []
        for idx, dep_file in enumerate(dependencies):
            raw_rel = dependency_paths[idx] if dependency_paths else (dep_file.filename or "")
            clean_rel = sanitize_relative_path(raw_rel)
            if clean_rel == main_filename:
                raise ValueError(f"Dependency path '{clean_rel}' conflicts with main payload.")
            dep_ext = Path(clean_rel).suffix.lower()
            if dep_ext not in settings.ALLOWED_DEPENDENCY_EXTENSIONS:
                raise UnsupportedFileExtensionError(dep_ext.lstrip("."))
            dep_local = request_staging / clean_rel
            dep_size = await _stream_upload_to_path(dep_file, dep_local)
            dep_records.append((clean_rel, str(dep_local), dep_size))

        return await manager.publish_version(
            asset=asset,
            department_name=department_name,
            local_usd_path=str(temp_local_path),
            author=author.strip(),
            comment=comment.strip(),
            dependency_files=dep_records,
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
    file: UploadFile = File(...),
    manager: UsdAMS = Depends(get_usd_ams),
):
    """Attach an external dependency (texture, UDIM, sub-layer) to a version."""
    dep_ext = Path(relative_path).suffix.lower()
    if dep_ext not in settings.ALLOWED_DEPENDENCY_EXTENSIONS:
        raise UnsupportedFileExtensionError(dep_ext.lstrip("."))

    asset = await manager.get_asset(asset_id)
    department = await manager.get_department(department_name, asset_id)

    cache_dir = settings.ensure_workspace_cache()
    temp_dep_path = cache_dir / f"dep_{asset.id}_{uuid.uuid4().hex}{dep_ext}"

    try:
        size_bytes = await _stream_upload_to_path(file, temp_dep_path)
        return await manager.attach_dependency_to_version(
            asset=asset,
            department=department,
            version_number=version_number,
            relative_path=relative_path,
            local_path=str(temp_dep_path),
            size_bytes=size_bytes,
        )
    finally:
        if temp_dep_path.exists():
            os.remove(temp_dep_path)


@router.put(
    "/assets/{asset_id}/departments/{department_name}/versions/{version_number}/review",
    response_model=VersionResponse,
    status_code=status.HTTP_200_OK,
)
async def update_version_review(
    asset_id: int,
    department_name: DepartmentPathParam,
    version_number: int,
    reviewer: str = Form(..., min_length=1, max_length=64),
    review_comment: str = Form("", max_length=256),
    review_status: Literal["In progress", "Rejected", "Approved"] = Form(...),
    manager: UsdAMS = Depends(get_usd_ams),
):
    asset = await manager.get_asset(asset_id)
    department = await manager.get_department(department_name, asset_id)

    return await manager.add_review_to_version(
        asset,
        department,
        version_number,
        review_status,
        reviewer.strip(),
        review_comment.strip() or None,
    )


@router.get(
    "/assets/{asset_id}/resolve",
    response_class=FileResponse,
    status_code=status.HTTP_200_OK,
)
async def resolve_and_download_latest(
    asset_id: int, manager: UsdAMS = Depends(get_usd_ams)
):
    """
    Download latest approved master assembly and its dependencies packaged as a
    self-contained USDZ file.
    """
    asset = await manager.get_asset(asset_id)

    cache_dir = str(settings.ensure_workspace_cache())
    resolved_local_file = await manager.resolve_asset(asset, cache_dir)

    return FileResponse(
        path=resolved_local_file,
        filename=f"{asset.name}.usdz",
        media_type="model/vnd.usdz+zip",
        background=BackgroundTask(
            lambda p=resolved_local_file: os.remove(p) if os.path.exists(p) else None
        ),
    )


@router.get(
    "/assets/{asset_id}/resolve/manifest",
    response_model=AssetResolveManifestResponse,
    status_code=status.HTTP_200_OK,
)
async def resolve_asset_manifest(
    asset_id: int, manager: UsdAMS = Depends(get_usd_ams)
):
    """
    Return pre-signed URLs and SHA-256 checksums for the latest approved master
    assembly, its USD layers, and external dependencies (DCC / ArResolver endpoint).
    """
    asset = await manager.get_asset(asset_id)
    return await manager.resolve_asset_manifest(asset)
