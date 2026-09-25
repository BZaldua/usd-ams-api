import os
import shutil

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from config.settings import settings
from src.api.schemas import (
    AssetCreate,
    AssetListResponse,
    AssetResponse,
    VersionResponse,
)
from src.exceptions import UnsupportedFileExtensionError
from src.manager import UsdAMS

router = APIRouter(prefix="/api/v1", tags=["AMS Production Pipeline"])

manager = UsdAMS()


@router.get("/assets", response_model=AssetListResponse)
async def get_all_assets():
    """Return a list of all Assets"""
    assets = await manager.get_all_assets()
    return {"assets": assets}


@router.post(
    "/assets", response_model=AssetResponse, status_code=status.HTTP_201_CREATED
)
async def create_asset(asset_data: AssetCreate):
    """Create new Asset."""
    asset = await manager.save_asset(
        name=asset_data.name, asset_type=asset_data.asset_type
    )
    return asset


@router.get("/assets/{name}", response_model=AssetResponse)
async def get_asset(name: str):
    """Get metadata of an Asset given its name."""
    asset = await manager.get_asset(name)
    return asset


@router.post(
    "/assets/{asset_name}/publish",
    response_model=VersionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def publish_usd_version(
    asset_name: str,
    department_name: str = Form(...),
    author: str = Form(...),
    comment: str = Form(""),
    file: UploadFile = File(...),
):
    # 1. Validate extension
    ext = file.filename.split(".")[-1].lower() if file.filename else ""
    if ext not in ["usd", "usda", "usdc"]:
        raise UnsupportedFileExtensionError(ext)

    # 2. Save file in cache
    temp_local_path = settings.WORKSPACE_CACHE / f"upload_{asset_name}_{file.filename}"
    try:
        with temp_local_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 3. Save tmp file
        version_record = await manager.publish_version(
            asset_name=asset_name,
            department_name=department_name,
            local_usd_path=str(temp_local_path),
            author=author,
            comment=comment,
        )
        return version_record

    finally:
        # Clear cache
        if temp_local_path.exists():
            os.remove(temp_local_path)


@router.get(
    "/assets/{asset_name}/{department_name}/resolve", response_class=FileResponse
)
async def resolve_and_download_latest(asset_name: str, department_name: str):
    """
    Downloads latest stable version of an asset into local workspace and sends content
    to the artist as a binary flow.
    """
    server_cache_dir = str(settings.WORKSPACE_CACHE)
    # Get from Object storate to cache
    resolved_local_file = await manager.get_latest_version_path(
        asset_name, department_name, server_cache_dir
    )

    return FileResponse(
        path=resolved_local_file,
        filename=os.path.basename(resolved_local_file),
        media_type="application/octet-stream",
    )
