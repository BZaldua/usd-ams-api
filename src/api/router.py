import os
import shutil
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from fastapi.responses import FileResponse

from config.settings import settings
from src.api.schemas import (
    AssetCreate,
    AssetResponse,
    AssetsListResponse,
    AssetTypesListResponse,
    DepartmentsResponse,
    VersionResponse,
    VersionsListResponse,
)
from src.dependencies import get_usd_ams
from src.exceptions import UnsupportedFileExtensionError
from src.manager import UsdAMS

router = APIRouter(prefix="/api/v1", tags=["AMS - API"])


@router.get(
    "/assets", response_model=AssetsListResponse, status_code=status.HTTP_200_OK
)
async def get_all_assets(manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Assets"""
    assets = await manager.list_assets()
    return {"assets": assets}


@router.get(
    "/assets/types",
    response_model=AssetTypesListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_all_asset_types(manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Asset types"""
    types = await manager.list_asset_types()
    return {"types": types}


@router.get(
    "/asset/{asset_id}/departments",
    response_model=DepartmentsResponse,
    status_code=status.HTTP_200_OK,
)
async def get_all_departments(asset_id: int, manager: UsdAMS = Depends(get_usd_ams)):
    """Return a list of all Departments"""
    departments = await manager.list_departments(asset_id)
    return {"departments": departments}


@router.get(
    "/asset/{asset_id}/departments/{department_name}/versions",
    response_model=VersionsListResponse,
    status_code=status.HTTP_200_OK,
)
async def get_asset_versions(
    asset_id: int, department_name: str, manager: UsdAMS = Depends(get_usd_ams)
):
    """Return list of versions of Asset - Department"""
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
    asset = await manager.save_asset(
        name=asset_data.name, asset_type=asset_data.asset_type
    )
    return asset


@router.post(
    "/assets/{asset_id}/departments/{department_name}/publish",
    response_model=VersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def publish_usd_version(
    asset_id: int,
    department_name: str,
    author: str = Form(...),
    comment: str = Form(""),
    file: UploadFile = File(...),
    manager: UsdAMS = Depends(get_usd_ams),
):
    # 1. Validate extension
    ext = file.filename.split(".")[-1].lower() if file.filename else ""
    if ext not in ["usd", "usda", "usdc"]:
        raise UnsupportedFileExtensionError(ext)

    # 2. Fetch Asset & Department content
    asset = await manager.get_asset(asset_id)
    department = await manager.get_or_create_department(department_name, asset_id)

    # 2. Save file in cache
    temp_local_path = settings.WORKSPACE_CACHE / f"upload_{asset.name}_{file.filename}"
    try:
        with temp_local_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 3. Save tmp file
        version_record = await manager.publish_version(
            asset=asset,
            department=department,
            local_usd_path=str(temp_local_path),
            author=author,
            comment=comment,
        )
        return version_record

    finally:
        # Clear cache
        if temp_local_path.exists():
            os.remove(temp_local_path)


@router.put(
    "/assets/{asset_id}/departments/{department_name}/versions/{version_number}/review"
)
async def update_version_review(
    asset_id: int,
    department_name: str,
    version_number: int,
    reviewer: str = Form(""),
    review_comment: str = Form(""),
    review_status: Literal["In progress", "Rejected", "Approved"] = Form(...),
    manager: UsdAMS = Depends(get_usd_ams),
):
    asset = await manager.get_asset(asset_id)
    department = await manager.get_department(department_name, asset_id)

    updated_version = await manager.add_review_to_version(
        asset, department, version_number, review_status, reviewer, review_comment
    )
    return updated_version


@router.get(
    "/assets/{asset_id}/resolve",
    response_class=FileResponse,
    status_code=status.HTTP_200_OK,
)
async def resolve_and_download_latest(
    asset_id: int, manager: UsdAMS = Depends(get_usd_ams)
):
    """
    Downloads latest stable version of an asset into local workspace and sends content
    to the artist as a binary flow.
    """
    asset = await manager.get_asset(asset_id)

    server_cache_dir = str(settings.WORKSPACE_CACHE)
    # Get from Object storate to cache
    resolved_local_file = await manager.resolve_asset(asset, server_cache_dir)

    return FileResponse(
        path=resolved_local_file,
        filename=os.path.basename(resolved_local_file),
        media_type="application/octet-stream",
    )
