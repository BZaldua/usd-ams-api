from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class DepartmentsResponse(BaseModel):
    departments: List[str]


class AssetCreate(BaseModel):
    name: str = Field(
        ...,
        min_length=3,
        max_length=64,
        pattern=r"^[a-zA-Z0-9_]+$",
        json_schema_extra={"examples": ["char_hero_knight"]},
    )
    asset_type: str = Field(
        ...,
        min_length=2,
        max_length=32,
        pattern=r"^[a-zA-Z0-9_-]+$",
        json_schema_extra={"examples": ["character"]},
    )


class AssetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    asset_type: str
    created_at: datetime


class AssetsListResponse(BaseModel):
    assets: List[AssetResponse]


class AssetTypesListResponse(BaseModel):
    types: List[str]


class ReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    reviewer: Optional[str] = None
    comment: Optional[str] = None
    created_at: datetime


class AssetDependencyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    relative_path: str
    storage_key: str
    checksum_sha256: str
    size_bytes: int
    created_at: datetime


class VersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version_number: int
    storage_key: str
    usd_format: str
    up_axis: str
    meters_per_unit: float
    checksum_sha256: str
    author: str
    comment: Optional[str] = None
    review_status: str
    review: Optional[ReviewResponse] = None
    reviews: List[ReviewResponse] = Field(default_factory=list)
    dependencies: List[AssetDependencyResponse] = Field(default_factory=list)
    created_at: datetime


class VersionsListResponse(BaseModel):
    versions: List[VersionResponse]


class ManifestResourceItem(BaseModel):
    relative_path: str
    storage_key: str
    url: str
    checksum_sha256: Optional[str] = None


class AssetResolveManifestResponse(BaseModel):
    asset_id: int
    asset_name: str
    master_version: int
    master_storage_key: str
    master_url: str
    master_checksum_sha256: str
    preview_storage_key: Optional[str] = None
    preview_url: Optional[str] = None
    components: List[ManifestResourceItem]
    dependencies: List[ManifestResourceItem] = Field(default_factory=list)
