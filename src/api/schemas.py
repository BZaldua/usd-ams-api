from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class AssetCreate(BaseModel):
    name: str = Field(..., min_length=3, max_length=64, example="char_hero_knight")
    asset_type: str = Field(..., min_length=2, max_length=32, example="character")


class VersionResponse(BaseModel):
    id: int
    version_number: int
    storage_key: str
    usd_format: str
    up_axis: str
    author: str
    comment: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AssetResponse(BaseModel):
    id: int
    name: str
    asset_type: str
    created_at: datetime

    class Config:
        from_attributes = True


class VersionResponse(BaseModel):
    id: int
    version_number: int
    storage_key: str
    usd_format: str
    author: str
    comment: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class DepartmentResponse(BaseModel):
    id: int
    name: str
    versions: List[VersionResponse]

    class Config:
        from_attributes = True


class AssetDetailResponse(BaseModel):
    id: int
    name: str
    asset_type: str
    created_at: datetime
    departments: List[DepartmentResponse]


class AssetListResponse(BaseModel):
    assets: List[AssetDetailResponse]

    class Config:
        from_attributes = True
