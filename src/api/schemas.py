from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class DepartmentsResponse(BaseModel):
    departments: List[str]


class AssetCreate(BaseModel):
    name: str = Field(..., min_length=3, max_length=64, example="char_hero_knight")
    asset_type: str = Field(..., min_length=2, max_length=32, example="character")


class AssetResponse(BaseModel):
    id: int
    name: str
    asset_type: str
    media: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class AssetsListResponse(BaseModel):
    assets: List[AssetResponse]


class AssetTypesListResponse(BaseModel):
    types: List[str]


class ReviewResponse(BaseModel):
    status: str
    reviewer: Optional[str] = None
    comment: Optional[str] = None


class VersionResponse(BaseModel):
    version_number: int
    storage_key: str
    usd_format: str
    author: str
    comment: Optional[str] = None
    review: ReviewResponse
    created_at: datetime

    class Config:
        from_attributes = True


class VersionsListResponse(BaseModel):
    versions: List[VersionResponse]
