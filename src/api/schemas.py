from datetime import datetime
from typing import List, Literal, Optional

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
    variant_name: str = "default"
    version_number: int
    storage_key: str
    generate_proxy: bool = True
    has_proxy: bool = False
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
    variants_manifest: dict[str, dict[str, int]] = Field(default_factory=dict)


DependencyNodeType = Literal["layer", "asset", "unresolved"]
DependencyArcType = Literal["root", "sublayer", "reference", "payload", "asset_attr"]
DependencyStatus = Literal["ok", "broken", "missing_in_storage", "cycle"]


class DependencyEdgeResponse(BaseModel):
    source_path: str
    target_path: str
    authored_path: str
    arc_type: DependencyArcType
    prim_path: Optional[str] = None
    variant_context: Optional[str] = None
    status: DependencyStatus


class BrokenDependencyResponse(BaseModel):
    source_path: str
    authored_path: str
    normalized_path: Optional[str] = None
    arc_type: DependencyArcType
    prim_path: Optional[str] = None
    variant_context: Optional[str] = None
    reason: Literal["unresolved_usd_path", "missing_in_storage", "non_portable_path"]


class DependencyTreeNodeResponse(BaseModel):
    path: str
    authored_path: Optional[str] = None
    node_type: DependencyNodeType
    arc_type: DependencyArcType
    prim_path: Optional[str] = None
    variant_context: Optional[str] = None
    status: DependencyStatus
    is_shared: bool = False
    children: List["DependencyTreeNodeResponse"] = Field(default_factory=list)


class AffectedEntityResponse(BaseModel):
    asset_id: int
    asset_name: str
    asset_type: str
    master_version: Optional[int] = None
    depth: int
    dependency_path: List[str] = Field(default_factory=list)


class ImpactSummaryResponse(BaseModel):
    target_asset_id: int
    target_asset_name: str
    target_department: Optional[str] = None
    target_version: Optional[int] = None
    affected_masters: List[int] = Field(default_factory=list)
    affected_assets: List[AffectedEntityResponse] = Field(default_factory=list)
    affected_scenes: List[AffectedEntityResponse] = Field(default_factory=list)


class DependencyGraphSummaryResponse(BaseModel):
    total_layers: int
    total_assets: int
    total_edges: int
    broken_count: int
    has_cycles: bool
    affected_assets_count: int
    affected_scenes_count: int


class AssetDependencyGraphResponse(BaseModel):
    asset_id: int
    asset_name: str
    root_storage_key: str
    root_label: str
    master_version: Optional[int] = None
    department: Optional[str] = None
    version_number: Optional[int] = None
    summary: DependencyGraphSummaryResponse
    layers: List[str] = Field(default_factory=list)
    assets: List[str] = Field(default_factory=list)
    broken_paths: List[BrokenDependencyResponse] = Field(default_factory=list)
    edges: List[DependencyEdgeResponse] = Field(default_factory=list)
    tree: Optional[DependencyTreeNodeResponse] = None
    impact: ImpactSummaryResponse


DiffChangeStatus = Literal["added", "removed", "modified"]
PrimTreeDiffStatus = Literal["unchanged", "added", "removed", "modified"]
DiffImageSource = Literal["preview_frames", "rendered", "cached", "unavailable"]


class MeshGeometryDeltaResponse(BaseModel):
    prim_path: str
    status: DiffChangeStatus
    v1_vertices: int
    v2_vertices: int
    vertices_delta: int
    v1_polygons: int
    v2_polygons: int
    polygons_delta: int


class GeometryDiffResponse(BaseModel):
    v1_vertices: int
    v2_vertices: int
    vertices_delta: int
    v1_polygons: int
    v2_polygons: int
    polygons_delta: int
    mesh_changes: List[MeshGeometryDeltaResponse] = Field(default_factory=list)


class PrimSummaryResponse(BaseModel):
    path: str
    type_name: str
    kind: Optional[str] = None


class PrimTypeChangeResponse(BaseModel):
    path: str
    v1_type: str
    v2_type: str


class PrimDiffTreeNodeResponse(BaseModel):
    path: str
    name: str
    type_name: str
    previous_type_name: Optional[str] = None
    kind: Optional[str] = None
    status: PrimTreeDiffStatus
    children: List["PrimDiffTreeNodeResponse"] = Field(default_factory=list)


class PrimTreeDiffResponse(BaseModel):
    v1_total_prims: int
    v2_total_prims: int
    added: List[PrimSummaryResponse] = Field(default_factory=list)
    removed: List[PrimSummaryResponse] = Field(default_factory=list)
    type_changed: List[PrimTypeChangeResponse] = Field(default_factory=list)
    tree: Optional[PrimDiffTreeNodeResponse] = None


class MaterialBindingChangeResponse(BaseModel):
    prim_path: str
    v1_material: Optional[str] = None
    v2_material: Optional[str] = None


class MaterialDiffResponse(BaseModel):
    added: List[str] = Field(default_factory=list)
    removed: List[str] = Field(default_factory=list)
    v1_materials: List[str] = Field(default_factory=list)
    v2_materials: List[str] = Field(default_factory=list)
    binding_changes: List[MaterialBindingChangeResponse] = Field(default_factory=list)


class DiffImageResponse(BaseModel):
    available: bool
    storage_key: Optional[str] = None
    url: Optional[str] = None
    format: str = "png"
    source: DiffImageSource
    width: Optional[int] = None
    height: Optional[int] = None
    unavailable_reason: Optional[str] = None


class AssetDiffResponse(BaseModel):
    asset_id: int
    asset_name: str
    department: Optional[str] = None
    variants: Optional[dict[str, str]] = None
    v1: int
    v2: int
    v1_storage_key: str
    v2_storage_key: str
    geometry: GeometryDiffResponse
    prim_tree: PrimTreeDiffResponse
    materials: MaterialDiffResponse
    side_by_side_image: DiffImageResponse
