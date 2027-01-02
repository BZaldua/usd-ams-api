import shutil
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pxr import Sdf, Usd, UsdGeom, UsdShade
from sqlalchemy import Boolean

from server import app
from src.database.models import (
    Asset,
    AssetDependency,
    AssetDependencyEdge,
    Department,
    MasterAssembly,
    Version,
)
from src.dependencies import get_usd_ams
from src.manager import UsdAMS
from src.storage.paths import AssetStoragePaths
from src.usd.core import UsdCore

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


class InMemoryStorageClient:
    """In-memory fake satisfying StorageClientProtocol for dependency graph tests."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def upload_file(self, local_path: str, storage_key: str) -> None:
        self.objects[storage_key] = Path(local_path).read_bytes()

    def download_file(self, storage_key: str, dest_path: str) -> None:
        if storage_key not in self.objects:
            raise FileNotFoundError(f"Missing key {storage_key}")
        Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
        Path(dest_path).write_bytes(self.objects[storage_key])

    def delete_file(self, storage_key: str) -> None:
        self.objects.pop(storage_key, None)

    def file_exists(self, storage_key: str) -> bool:
        return storage_key in self.objects

    def generate_presigned_url(self, storage_key: str, expires_in: int = 3600) -> str:
        return f"https://storage.local/ams/{storage_key}?expires={expires_in}"


def _make_session_mock():
    session = AsyncMock()
    session.add = MagicMock()
    session.add_all = MagicMock()
    session.begin_nested = MagicMock()
    nested_cm = AsyncMock()
    nested_cm.__aenter__.return_value = None
    nested_cm.__aexit__.return_value = False
    session.begin_nested.return_value = nested_cm
    return session


def _create_simple_stage(
    file_path: Path,
    root_name: str = "Root",
    sublayers: list[str] | None = None,
    references: list[tuple[str, str]] | None = None,
    payloads: list[tuple[str, str]] | None = None,
    textures: list[tuple[str, str]] | None = None,
) -> Path:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    stage = Usd.Stage.CreateNew(str(file_path))
    UsdGeom.SetStageUpAxis(stage, "Y")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = stage.DefinePrim(f"/{root_name}", "Xform")
    stage.SetDefaultPrim(root)

    if sublayers:
        stage.GetRootLayer().subLayerPaths = sublayers

    for prim_name, ref_path in references or []:
        prim = stage.DefinePrim(f"/{root_name}/{prim_name}", "Xform")
        prim.GetReferences().AddReference(ref_path)

    for prim_name, payload_path in payloads or []:
        prim = stage.DefinePrim(f"/{root_name}/{prim_name}", "Xform")
        prim.GetPayloads().AddPayload(payload_path)

    for shader_name, tex_path in textures or []:
        shader = UsdShade.Shader.Define(stage, f"/{root_name}/Mat/{shader_name}")
        shader.CreateIdAttr("UsdUVTexture")
        shader.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(Sdf.AssetPath(tex_path))

    stage.GetRootLayer().Save()
    return file_path


def _count_tree_nodes(node: dict) -> int:
    return 1 + sum(_count_tree_nodes(child) for child in node.get("children", []))


def test_analyze_dependencies_valid_master_without_leaking_temp_paths(tmp_path: Path):
    model_dir = tmp_path / "model"
    rig_dir = tmp_path / "rig"
    lookdev_dir = tmp_path / "lookdev"
    (lookdev_dir / "textures").mkdir(parents=True)
    model_dir.mkdir()
    rig_dir.mkdir()

    shutil.copy(FIXTURES_DIR / "cube_model.usda", model_dir / "cube_model_v001.usda")
    shutil.copy(FIXTURES_DIR / "cube_rig.usda", rig_dir / "cube_rig_v001.usda")
    shutil.copy(FIXTURES_DIR / "cube_lookdev.usda", lookdev_dir / "cube_lookdev_v001.usda")
    shutil.copy(
        FIXTURES_DIR / "textures" / "albedo.png",
        lookdev_dir / "textures" / "albedo.png",
    )

    master_path = UsdCore.create_master(
        asset_name="cube",
        components={
            "model": "assets/cube/model/cube_model_v001.usda",
            "rig": "assets/cube/rig/cube_rig_v001.usda",
            "lookdev": "assets/cube/lookdev/cube_lookdev_v001.usda",
        },
        output_dir=str(tmp_path),
        master_version_str="v001",
    )

    result = UsdCore.analyze_dependencies(master_path, str(tmp_path))
    assert result["has_cycles"] is False
    assert result["broken_paths"] == []
    assert result["root_label"] == "./cube_master_v001.usda"
    assert "./model/cube_model_v001.usda" in result["layers"]
    assert "./rig/cube_rig_v001.usda" in result["layers"]
    assert "./lookdev/cube_lookdev_v001.usda" in result["layers"]
    assert "./lookdev/textures/albedo.png" in result["assets"]
    assert result["tree"] is not None

    edge_contexts = {
        e["target_path"]: e.get("variant_context")
        for e in result["edges"]
        if e["source_path"] == "./cube_master_v001.usda"
    }
    assert edge_contexts["./model/cube_model_v001.usda"] == "geo:default"
    assert edge_contexts["./lookdev/cube_lookdev_v001.usda"] == "shading:default"
    assert edge_contexts["./rig/cube_rig_v001.usda"] is None

    serialized = str(result)
    assert str(tmp_path).replace("\\", "/") not in serialized
    assert str(tmp_path) not in serialized


def test_analyze_dependencies_detects_broken_missing_and_non_portable_paths(
    tmp_path: Path,
):
    root_path = _create_simple_stage(
        tmp_path / "asset.usda",
        root_name="Prop",
        references=[
            ("MissingRef", "./missing_geo.usda"),
            ("AbsRef", "C:/Users/artist/local_mesh.usda"),
        ],
        textures=[("MissingStorageTex", "./textures/roughness.exr")],
    )

    result = UsdCore.analyze_dependencies(
        str(root_path),
        str(tmp_path),
        missing_storage_paths={"./textures/roughness.exr"},
    )

    reasons_by_authored = {
        item["authored_path"]: item["reason"] for item in result["broken_paths"]
    }
    assert reasons_by_authored["./missing_geo.usda"] == "unresolved_usd_path"
    assert reasons_by_authored["C:/Users/artist/local_mesh.usda"] == "non_portable_path"
    assert reasons_by_authored["./textures/roughness.exr"] == "missing_in_storage"


@pytest.mark.parametrize("include_tree", [True, False])
def test_analyze_dependencies_handles_cycles_safely(tmp_path: Path, include_tree: bool):
    layer_a = _create_simple_stage(
        tmp_path / "a.usda", root_name="A", references=[("ToB", "./b.usda")]
    )
    _create_simple_stage(
        tmp_path / "b.usda", root_name="B", references=[("ToA", "./a.usda")]
    )

    result = UsdCore.analyze_dependencies(
        str(layer_a), str(tmp_path), include_tree=include_tree
    )

    assert result["has_cycles"] is True
    assert any(edge["status"] == "cycle" for edge in result["edges"])
    if include_tree:
        b_node = result["tree"]["children"][0]
        assert b_node["children"][0]["status"] == "cycle"
    else:
        assert result["tree"] is None


def test_analyze_dependencies_diamond_dag_deduplicates_edges_and_tree(tmp_path: Path):
    # Build a 10-level diamond chain (naive DFS would visit 2^10 = 1024+ branches).
    leaf = _create_simple_stage(
        tmp_path / "leaf.usda", root_name="Leaf"
    )
    # Attach a real texture file so leaf also has an asset node
    tex_file = tmp_path / "shared_tex.png"
    tex_file.write_bytes(b"PNG")
    _create_simple_stage(
        tmp_path / "leaf_with_tex.usda",
        root_name="Leaf",
        textures=[("Tex", "./shared_tex.png")],
    )
    prev_pair = [leaf, tmp_path / "leaf_with_tex.usda"]
    for level in range(10):
        left = _create_simple_stage(
            tmp_path / f"l{level}_a.usda",
            root_name=f"L{level}A",
            references=[
                ("P0", f"./{prev_pair[0].name}"),
                ("P1", f"./{prev_pair[1].name}"),
            ],
        )
        right = _create_simple_stage(
            tmp_path / f"l{level}_b.usda",
            root_name=f"L{level}B",
            references=[
                ("P0", f"./{prev_pair[0].name}"),
                ("P1", f"./{prev_pair[1].name}"),
            ],
        )
        prev_pair = [left, right]

    root = _create_simple_stage(
        tmp_path / "root.usda",
        root_name="Root",
        references=[
            ("Left", f"./{prev_pair[0].name}"),
            ("Right", f"./{prev_pair[1].name}"),
        ],
    )

    result = UsdCore.analyze_dependencies(str(root), str(tmp_path), include_tree=True)
    assert result["has_cycles"] is False
    # Unique edges: 2 from root + 10 * 2 * 2 = 42, plus 1 texture edge = 43
    assert len(result["edges"]) == 43
    # Confirm edges are strictly unique per (source, target, arc_type, prim_path)
    edge_keys = {
        (e["source_path"], e["target_path"], e["arc_type"], e["prim_path"])
        for e in result["edges"]
    }
    assert len(edge_keys) == len(result["edges"])
    # Linear tree expansion instead of exponential 2^10 blowup
    assert _count_tree_nodes(result["tree"]) < 80

    # Shared layer referenced a second time must be flagged is_shared=True
    left_children = result["tree"]["children"][0]["children"]
    right_children = result["tree"]["children"][1]["children"]
    assert all(child["is_shared"] is False for child in left_children)
    assert all(child["is_shared"] is True for child in right_children)


def test_parse_referenced_asset_name_variants():
    assert (
        AssetStoragePaths.parse_referenced_asset_name(
            "../char_hero/char_hero_master_v001.usda",
            "set_castle",
            source_storage_key="assets/set_castle/set_castle_master_v001.usda",
        )
        == "char_hero"
    )
    assert (
        AssetStoragePaths.parse_referenced_asset_name(
            "../../char_hero/char_hero_master_v001.usda",
            "set_castle",
            source_storage_key="assets/set_castle/layout/set_castle_layout_v001.usda",
        )
        == "char_hero"
    )
    assert (
        AssetStoragePaths.parse_referenced_asset_name(
            "ams://assets/prop_sword/master",
            "char_hero",
        )
        == "prop_sword"
    )
    assert (
        AssetStoragePaths.parse_referenced_asset_name(
            "./textures/albedo.png",
            "char_hero",
        )
        is None
    )


def test_asset_dependency_edge_model_schema_constraints():
    table = AssetDependencyEdge.__table__
    assert isinstance(table.c.is_resolved.type, Boolean)

    composite_indexes = {
        idx.name: [col.name for col in idx.columns] for idx in table.indexes
    }
    assert composite_indexes["ix_asset_dependency_edges_target_source"] == [
        "target_asset_id",
        "source_asset_id",
    ]


@pytest.mark.asyncio
async def test_manager_analyze_dependencies_reports_missing_storage_without_404(
    tmp_path: Path,
):
    session = _make_session_mock()
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    model_key = "assets/cube/model/cube_model_v001.usda"
    lookdev_key = "assets/cube/lookdev/cube_lookdev_v001.usda"
    missing_dep_key = "assets/cube/lookdev/dependencies/v001/textures/albedo.png"

    storage.objects[model_key] = (FIXTURES_DIR / "cube_model.usda").read_bytes()
    storage.objects[lookdev_key] = (FIXTURES_DIR / "cube_lookdev.usda").read_bytes()
    # Intentionally omit missing_dep_key from storage to simulate a broken S3 object

    master_path = UsdCore.create_master(
        asset_name="cube",
        components={
            "model": model_key,
            "lookdev": lookdev_key,
        },
        output_dir=str(tmp_path),
        master_version_str="v001",
    )
    master_key = "assets/cube/cube_master_v001.usda"
    storage.objects[master_key] = Path(master_path).read_bytes()

    asset = Asset(id=1, name="cube", asset_type="prop")
    master_record = MasterAssembly(
        id=1,
        asset_id=1,
        version_number=1,
        storage_key=master_key,
        checksum_sha256="sha_master",
        component_versions={"model": 1, "lookdev": 1},
    )
    dep_record = AssetDependency(
        id=1,
        version_id=3,
        relative_path="textures/albedo.png",
        storage_key=missing_dep_key,
        checksum_sha256="sha_tex",
        size_bytes=123,
    )

    ams.repo.get_latest_master_assembly = AsyncMock(return_value=master_record)
    ams.repo.get_dependencies_by_storage_keys = AsyncMock(return_value=[dep_record])
    ams.repo.get_reverse_impacted_assets = AsyncMock(
        return_value=[
            {
                "asset_id": 10,
                "asset_name": "set_courtyard",
                "asset_type": "set",
                "master_version": 2,
                "depth": 1,
                "dependency_path": ["cube", "set_courtyard"],
            },
            {
                "asset_id": 11,
                "asset_name": "prop_crate_stack",
                "asset_type": "prop",
                "master_version": 1,
                "depth": 1,
                "dependency_path": ["cube", "prop_crate_stack"],
            },
        ]
    )

    report = await ams.analyze_asset_dependencies(asset=asset, include_tree=True)
    assert report["summary"]["broken_count"] == 1
    assert report["broken_paths"][0]["reason"] == "missing_in_storage"
    assert report["summary"]["affected_assets_count"] == 2
    assert report["summary"]["affected_scenes_count"] == 1
    assert report["impact"]["affected_scenes"][0]["asset_name"] == "set_courtyard"


@pytest.mark.asyncio
async def test_api_dependency_graph_and_impact_endpoints():
    now = datetime.now(timezone.utc)
    fake_manager = MagicMock()
    fake_manager.get_asset = AsyncMock(
        return_value=SimpleNamespace(
            id=1, name="char_hero", asset_type="character", created_at=now
        )
    )
    impact_payload = {
        "target_asset_id": 1,
        "target_asset_name": "char_hero",
        "target_department": "model",
        "target_version": 2,
        "affected_masters": [3],
        "affected_assets": [
            {
                "asset_id": 5,
                "asset_name": "set_castle",
                "asset_type": "set",
                "master_version": 2,
                "depth": 1,
                "dependency_path": ["char_hero", "set_castle"],
            }
        ],
        "affected_scenes": [
            {
                "asset_id": 5,
                "asset_name": "set_castle",
                "asset_type": "set",
                "master_version": 2,
                "depth": 1,
                "dependency_path": ["char_hero", "set_castle"],
            }
        ],
    }
    fake_manager.calculate_asset_impact = AsyncMock(return_value=impact_payload)
    fake_manager.analyze_asset_dependencies = AsyncMock(
        return_value={
            "asset_id": 1,
            "asset_name": "char_hero",
            "root_storage_key": "assets/char_hero/char_hero_master_v003.usda",
            "root_label": "./char_hero_master_v003.usda",
            "master_version": 3,
            "department": None,
            "version_number": None,
            "summary": {
                "total_layers": 3,
                "total_assets": 1,
                "total_edges": 3,
                "broken_count": 0,
                "has_cycles": False,
                "affected_assets_count": 1,
                "affected_scenes_count": 1,
            },
            "layers": ["./char_hero_master_v003.usda"],
            "assets": ["./lookdev/textures/albedo.png"],
            "broken_paths": [],
            "edges": [],
            "tree": None,
            "impact": impact_payload,
        }
    )

    app.dependency_overrides[get_usd_ams] = lambda: fake_manager
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp_graph = await client.get(
                "/api/v1/assets/1/dependencies/graph?include_tree=false"
            )
            assert resp_graph.status_code == 200
            assert resp_graph.json()["summary"]["affected_scenes_count"] == 1
            assert resp_graph.json()["tree"] is None

            resp_impact = await client.get(
                "/api/v1/assets/1/impact?department_name=model&version_number=2"
            )
            assert resp_impact.status_code == 200
            assert resp_impact.json()["affected_masters"] == [3]
            assert resp_impact.json()["affected_scenes"][0]["asset_name"] == "set_castle"
    finally:
        app.dependency_overrides.clear()
