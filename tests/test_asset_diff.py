from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from PIL import Image
from pxr import Kind, Usd, UsdGeom, UsdShade

from server import app
from src.database.models import Asset, Department, MasterAssembly, Version
from src.dependencies import get_usd_ams
from src.exceptions import DiffImageNotFoundError, MasterFileNotFoundError
from src.manager import UsdAMS
from src.preview.diff_image import compose_side_by_side_image, extract_frame_from_image
from src.preview.renderer import BlenderPreviewRenderer
from src.storage.paths import AssetStoragePaths
from src.usd.core import UsdCore


class InMemoryStorageClient:
    """In-memory fake satisfying StorageClientProtocol for diff tests."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.upload_calls: list[str] = []

    def upload_file(self, local_path: str, storage_key: str) -> None:
        self.objects[storage_key] = Path(local_path).read_bytes()
        self.upload_calls.append(storage_key)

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
    return session


def _create_quad_mesh(
    stage: Usd.Stage,
    prim_path: str,
    quad_count: int = 1,
    animated: bool = False,
) -> UsdGeom.Mesh:
    mesh = UsdGeom.Mesh.Define(stage, prim_path)
    points = []
    counts = []
    indices = []
    for idx in range(quad_count):
        base = idx * 4
        x0 = float(idx)
        points.extend(
            [
                (x0, 0.0, 0.0),
                (x0 + 1.0, 0.0, 0.0),
                (x0 + 1.0, 1.0, 0.0),
                (x0, 1.0, 0.0),
            ]
        )
        counts.append(4)
        indices.extend([base, base + 1, base + 2, base + 3])

    if animated:
        mesh.GetPointsAttr().Set(points, time=1.0)
        mesh.GetFaceVertexCountsAttr().Set(counts, time=1.0)
        mesh.GetFaceVertexIndicesAttr().Set(indices, time=1.0)
    else:
        mesh.GetPointsAttr().Set(points)
        mesh.GetFaceVertexCountsAttr().Set(counts)
        mesh.GetFaceVertexIndicesAttr().Set(indices)
    return mesh


def _create_stage_v1(file_path: Path) -> Path:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    stage = Usd.Stage.CreateNew(str(file_path))
    UsdGeom.SetStageUpAxis(stage, "Y")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)

    root = stage.DefinePrim("/Robot", "Xform")
    Usd.ModelAPI(root).SetKind(Kind.Tokens.component)
    stage.SetDefaultPrim(root)

    stage.DefinePrim("/Robot/Geom", "Scope")
    body = _create_quad_mesh(stage, "/Robot/Geom/Body", quad_count=2)
    _create_quad_mesh(stage, "/Robot/Geom/OldAntenna", quad_count=1)
    stage.DefinePrim("/Robot/Rig", "Xform")

    stage.DefinePrim("/Robot/Materials", "Scope")
    base_mat = UsdShade.Material.Define(stage, "/Robot/Materials/BaseMat")
    UsdShade.MaterialBindingAPI.Apply(body.GetPrim()).Bind(base_mat)

    stage.GetRootLayer().Save()
    return file_path


def _create_stage_v2(file_path: Path) -> Path:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    stage = Usd.Stage.CreateNew(str(file_path))
    UsdGeom.SetStageUpAxis(stage, "Y")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)

    root = stage.DefinePrim("/Robot", "Xform")
    Usd.ModelAPI(root).SetKind(Kind.Tokens.component)
    stage.SetDefaultPrim(root)

    stage.DefinePrim("/Robot/Geom", "Scope")
    body = _create_quad_mesh(stage, "/Robot/Geom/Body", quad_count=4)
    _create_quad_mesh(stage, "/Robot/Geom/Shield", quad_count=3)
    # Type changed from Xform to Scope
    stage.DefinePrim("/Robot/Rig", "Scope")

    stage.DefinePrim("/Robot/Materials", "Scope")
    UsdShade.Material.Define(stage, "/Robot/Materials/BaseMat")
    chrome_mat = UsdShade.Material.Define(stage, "/Robot/Materials/ChromeMat")
    UsdShade.MaterialBindingAPI.Apply(body.GetPrim()).Bind(chrome_mat)

    stage.GetRootLayer().Save()
    return file_path


def _make_gif_bytes(tmp_path: Path, name: str, colors: list[tuple[int, int, int]]) -> bytes:
    path = tmp_path / name
    frames = [Image.new("RGB", (64, 48), color) for color in colors]
    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=100,
        loop=0,
    )
    for img in frames:
        img.close()
    return path.read_bytes()


def test_usd_core_diff_stages_reports_geometry_prims_and_materials(tmp_path: Path):
    v1_path = _create_stage_v1(tmp_path / "robot_v001.usda")
    v2_path = _create_stage_v2(tmp_path / "robot_v002.usda")

    diff = UsdCore.diff_stages(str(v1_path), str(v2_path), include_tree=True)

    # Geometry: v1 = (2 + 1) quads = 12 verts / 3 polys; v2 = (4 + 3) quads = 28 verts / 7 polys
    geom = diff["geometry"]
    assert geom["v1_vertices"] == 12
    assert geom["v2_vertices"] == 28
    assert geom["vertices_delta"] == 16
    assert geom["v1_polygons"] == 3
    assert geom["v2_polygons"] == 7
    assert geom["polygons_delta"] == 4

    changes_by_path = {item["prim_path"]: item for item in geom["mesh_changes"]}
    assert changes_by_path["/Robot/Geom/Body"]["status"] == "modified"
    assert changes_by_path["/Robot/Geom/Body"]["vertices_delta"] == 8
    assert changes_by_path["/Robot/Geom/OldAntenna"]["status"] == "removed"
    assert changes_by_path["/Robot/Geom/Shield"]["status"] == "added"

    # Prim tree
    prim_tree = diff["prim_tree"]
    added_paths = [p["path"] for p in prim_tree["added"]]
    removed_paths = [p["path"] for p in prim_tree["removed"]]
    assert "/Robot/Geom/Shield" in added_paths
    assert "/Robot/Materials/ChromeMat" in added_paths
    assert "/Robot/Geom/OldAntenna" in removed_paths
    assert prim_tree["type_changed"] == [
        {"path": "/Robot/Rig", "v1_type": "Xform", "v2_type": "Scope"}
    ]
    assert prim_tree["tree"]["status"] == "modified"
    robot_node = prim_tree["tree"]["children"][0]
    assert robot_node["name"] == "Robot"
    assert robot_node["status"] == "modified"

    # Materials and bindings
    mats = diff["materials"]
    assert mats["added"] == ["/Robot/Materials/ChromeMat"]
    assert mats["removed"] == []
    assert mats["binding_changes"] == [
        {
            "prim_path": "/Robot/Geom/Body",
            "v1_material": "/Robot/Materials/BaseMat",
            "v2_material": "/Robot/Materials/ChromeMat",
        }
    ]


def test_usd_core_diff_identical_stages_and_animated_fallback(tmp_path: Path):
    v1_path = tmp_path / "anim_v001.usda"
    stage = Usd.Stage.CreateNew(str(v1_path))
    root = stage.DefinePrim("/Prop", "Xform")
    stage.SetDefaultPrim(root)
    _create_quad_mesh(stage, "/Prop/Mesh", quad_count=2, animated=True)
    stage.GetRootLayer().Save()

    diff = UsdCore.diff_stages(str(v1_path), str(v1_path), include_tree=False)
    assert diff["geometry"]["v1_vertices"] == 8
    assert diff["geometry"]["vertices_delta"] == 0
    assert diff["geometry"]["polygons_delta"] == 0
    assert diff["geometry"]["mesh_changes"] == []
    assert diff["prim_tree"]["added"] == []
    assert diff["prim_tree"]["removed"] == []
    assert diff["prim_tree"]["type_changed"] == []
    assert diff["prim_tree"]["tree"] is None
    assert diff["materials"]["added"] == []


def test_compose_side_by_side_image_extracts_gif_and_normalizes_height(tmp_path: Path):
    gif_v1 = tmp_path / "v1.gif"
    gif_v1.write_bytes(_make_gif_bytes(tmp_path, "tmp1.gif", [(200, 40, 40), (0, 255, 0)]))
    png_v2 = tmp_path / "v2.png"
    Image.new("RGB", (80, 96), (40, 120, 220)).save(png_v2)

    extracted = extract_frame_from_image(gif_v1, frame_index=0)
    assert extracted.size == (64, 48)
    extracted.close()

    output_png = tmp_path / "comparison.png"
    width, height = compose_side_by_side_image(
        v1_image_path=gif_v1,
        v2_image_path=png_v2,
        output_png_path=output_png,
        v1_label="robot | v001",
        v2_label="robot | v003",
        summary_text="Verts: +16  |  Polys: +4  |  Materials +1 / -0",
    )

    assert output_png.exists()
    with Image.open(output_png) as composed:
        assert composed.size == (width, height)
        # v1 scaled from 64x48 -> 128x96, v2 is 80x96, divider 4px => 212px wide
        assert width == 128 + 4 + 80
        # 40 header + 96 body + 30 footer = 166
        assert height == 166


def test_asset_storage_paths_diff_image_keys():
    assert (
        AssetStoragePaths.master_diff_image_key("robot", "v001", "v003")
        == "assets/robot/diffs/robot_master_v001_vs_v003.png"
    )
    assert (
        AssetStoragePaths.master_diff_image_key(
            "robot", "v001", "v003", variants_slug="geo-damaged_shading-night"
        )
        == "assets/robot/diffs/robot_master_v001_vs_v003_geo-damaged_shading-night.png"
    )
    assert (
        AssetStoragePaths.version_diff_image_key("robot", "model", "v001", "v002")
        == "assets/robot/model/diffs/robot_model_v001_vs_v002.png"
    )


def test_blender_preview_renderer_render_still_uses_single_frame(
    tmp_path: Path, monkeypatch
):
    usd_file = tmp_path / "asset.usda"
    usd_file.write_text("#usda 1.0\n", encoding="utf-8")
    out_png = tmp_path / "still.png"

    monkeypatch.setattr(
        "src.preview.renderer.shutil.which", lambda exe: "/usr/bin/blender"
    )
    captured_cmds = []

    def fake_run(cmd, capture_output=True, text=True, timeout=180, check=False):
        captured_cmds.append(cmd)
        frames_dir = Path(cmd[cmd.index("--output-dir") + 1])
        Image.new("RGB", (32, 32), (10, 20, 30)).save(frames_dir / "frame_0001.png")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("src.preview.renderer.subprocess.run", fake_run)

    renderer = BlenderPreviewRenderer(blender_executable="blender", frames=24)
    result = renderer.render_still(str(usd_file), str(out_png))
    assert result == str(out_png)
    assert out_png.exists()
    frames_arg_idx = captured_cmds[0].index("--frames") + 1
    assert captured_cmds[0][frames_arg_idx] == "1"


@pytest.mark.asyncio
async def test_manager_diff_master_versions_reuses_previews_and_caches_image(
    tmp_path: Path,
):
    session = _make_session_mock()
    storage = InMemoryStorageClient()
    ams = UsdAMS(session, storage)

    v1_file = _create_stage_v1(tmp_path / "robot_master_v001.usda")
    v2_file = _create_stage_v2(tmp_path / "robot_master_v003.usda")

    v1_key = "assets/robot/robot_master_v001.usda"
    v2_key = "assets/robot/robot_master_v003.usda"
    v1_prev_key = "assets/robot/robot_master_v001_preview.gif"
    v2_prev_key = "assets/robot/robot_master_v003_preview.gif"

    storage.objects[v1_key] = v1_file.read_bytes()
    storage.objects[v2_key] = v2_file.read_bytes()
    storage.objects[v1_prev_key] = _make_gif_bytes(tmp_path, "p1.gif", [(180, 50, 50)])
    storage.objects[v2_prev_key] = _make_gif_bytes(tmp_path, "p2.gif", [(50, 180, 90)])

    asset = Asset(id=1, name="robot", asset_type="character")
    master_v1 = MasterAssembly(
        id=1,
        asset_id=1,
        version_number=1,
        storage_key=v1_key,
        preview_storage_key=v1_prev_key,
        checksum_sha256="sha1",
        component_versions={"model": 1},
    )
    master_v3 = MasterAssembly(
        id=3,
        asset_id=1,
        version_number=3,
        storage_key=v2_key,
        preview_storage_key=v2_prev_key,
        checksum_sha256="sha3",
        component_versions={"model": 2},
    )

    ams.repo.get_master_assembly_by_version = AsyncMock(
        side_effect=lambda _aid, ver: {1: master_v1, 3: master_v3}.get(ver)
    )
    ams.repo.get_dependencies_by_storage_keys = AsyncMock(return_value=[])

    # First call renders & uploads the side-by-side PNG
    result = await ams.diff_asset_versions(asset=asset, v1=1, v2=3)
    assert result["geometry"]["vertices_delta"] == 16
    assert result["geometry"]["polygons_delta"] == 4
    assert result["materials"]["added"] == ["/Robot/Materials/ChromeMat"]
    assert result["side_by_side_image"]["available"] is True
    assert result["side_by_side_image"]["source"] == "preview_frames"
    expected_key = "assets/robot/diffs/robot_master_v001_vs_v003.png"
    assert result["side_by_side_image"]["storage_key"] == expected_key
    assert expected_key in storage.objects
    assert len(storage.upload_calls) == 1

    # Second call serves the cached PNG without re-uploading
    cached = await ams.diff_asset_versions(asset=asset, v1=1, v2=3)
    assert cached["side_by_side_image"]["source"] == "cached"
    assert cached["side_by_side_image"]["width"] == result["side_by_side_image"]["width"]
    assert len(storage.upload_calls) == 1

    # resolve_diff_image downloads the cached PNG locally
    local_png = await ams.resolve_diff_image(asset, 1, 3, str(tmp_path / "dl"))
    assert Path(local_png).exists()


@pytest.mark.asyncio
async def test_manager_diff_handles_missing_preview_and_renders_still_fallback(
    tmp_path: Path,
):
    session = _make_session_mock()
    storage = InMemoryStorageClient()

    fake_renderer = MagicMock()

    def fake_render_still(_usd_path: str, out_png: str) -> str:
        Image.new("RGB", (40, 40), (120, 120, 120)).save(out_png)
        return out_png

    fake_renderer.render_still = fake_render_still

    ams_no_render = UsdAMS(session, storage, preview_renderer=None)
    ams_with_render = UsdAMS(session, storage, preview_renderer=fake_renderer)

    v1_file = _create_stage_v1(tmp_path / "prop_v001.usda")
    v2_file = _create_stage_v2(tmp_path / "prop_v002.usda")
    v1_key = "assets/prop/model/prop_model_v001.usda"
    v2_key = "assets/prop/model/prop_model_v002.usda"
    storage.objects[v1_key] = v1_file.read_bytes()
    storage.objects[v2_key] = v2_file.read_bytes()

    asset = Asset(id=2, name="prop", asset_type="prop")
    dept = Department(id=10, asset_id=2, name="model")
    ver1 = Version(
        id=1,
        department_id=10,
        version_number=1,
        storage_key=v1_key,
        checksum_sha256="s1",
        dependencies=[],
    )
    ver2 = Version(
        id=2,
        department_id=10,
        version_number=2,
        storage_key=v2_key,
        checksum_sha256="s2",
        dependencies=[],
    )

    for manager in (ams_no_render, ams_with_render):
        manager.repo.get_department = AsyncMock(return_value=dept)
        manager.repo.get_version_by_asset_and_department = AsyncMock(
            side_effect=lambda _aid, _did, ver: {1: ver1, 2: ver2}.get(ver)
        )

    # Without preview or renderer, diff still succeeds with unavailable image
    res_unavail = await ams_no_render.diff_asset_versions(
        asset=asset, v1=1, v2=2, department_name="model"
    )
    assert res_unavail["side_by_side_image"]["available"] is False
    assert res_unavail["side_by_side_image"]["source"] == "unavailable"
    with pytest.raises(DiffImageNotFoundError):
        await ams_no_render.resolve_diff_image(
            asset, 1, 2, str(tmp_path / "dl"), department_name="model"
        )

    # With still renderer, side-by-side PNG is produced and uploaded
    res_rendered = await ams_with_render.diff_asset_versions(
        asset=asset, v1=1, v2=2, department_name="model"
    )
    assert res_rendered["side_by_side_image"]["available"] is True
    assert res_rendered["side_by_side_image"]["source"] == "rendered"


@pytest.mark.asyncio
async def test_api_diff_endpoints_and_errors(tmp_path: Path):
    now = datetime.now(timezone.utc)
    fake_png = tmp_path / "robot_diff.png"
    Image.new("RGB", (100, 60), (20, 40, 80)).save(fake_png)

    fake_manager = MagicMock()
    fake_manager.get_asset = AsyncMock(
        return_value=SimpleNamespace(
            id=1, name="robot", asset_type="character", created_at=now
        )
    )
    diff_payload = {
        "asset_id": 1,
        "asset_name": "robot",
        "department": None,
        "v1": 1,
        "v2": 3,
        "v1_storage_key": "assets/robot/robot_master_v001.usda",
        "v2_storage_key": "assets/robot/robot_master_v003.usda",
        "geometry": {
            "v1_vertices": 12,
            "v2_vertices": 28,
            "vertices_delta": 16,
            "v1_polygons": 3,
            "v2_polygons": 7,
            "polygons_delta": 4,
            "mesh_changes": [],
        },
        "prim_tree": {
            "v1_total_prims": 6,
            "v2_total_prims": 7,
            "added": [{"path": "/Robot/Geom/Shield", "type_name": "Mesh", "kind": None}],
            "removed": [],
            "type_changed": [],
            "tree": None,
        },
        "materials": {
            "added": ["/Robot/Materials/ChromeMat"],
            "removed": [],
            "v1_materials": ["/Robot/Materials/BaseMat"],
            "v2_materials": ["/Robot/Materials/BaseMat", "/Robot/Materials/ChromeMat"],
            "binding_changes": [],
        },
        "side_by_side_image": {
            "available": True,
            "storage_key": "assets/robot/diffs/robot_master_v001_vs_v003.png",
            "url": "https://storage.local/ams/assets/robot/diffs/robot_master_v001_vs_v003.png",
            "format": "png",
            "source": "preview_frames",
            "width": 100,
            "height": 60,
            "unavailable_reason": None,
        },
    }
    fake_manager.diff_asset_versions = AsyncMock(return_value=diff_payload)
    fake_manager.resolve_diff_image = AsyncMock(return_value=str(fake_png))

    app.dependency_overrides[get_usd_ams] = lambda: fake_manager
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.get(
                "/api/v1/assets/1/diff?v1=1&v2=3&include_tree=false&variants=geo:damaged,shading:night"
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["geometry"]["vertices_delta"] == 16
            assert body["geometry"]["polygons_delta"] == 4
            assert body["materials"]["added"] == ["/Robot/Materials/ChromeMat"]
            assert body["side_by_side_image"]["available"] is True
            assert fake_manager.diff_asset_versions.call_args.kwargs["variants"] == (
                "geo:damaged,shading:night"
            )

            invalid_resp = await client.get("/api/v1/assets/1/diff?v1=0&v2=3")
            assert invalid_resp.status_code == 422

            img_resp = await client.get("/api/v1/assets/1/diff/image?v1=1&v2=3")
            assert img_resp.status_code == 200
            assert img_resp.headers["content-type"] == "image/png"

            fake_manager.diff_asset_versions = AsyncMock(
                side_effect=MasterFileNotFoundError(version_number=99)
            )
            missing_resp = await client.get("/api/v1/assets/1/diff?v1=1&v2=99")
            assert missing_resp.status_code == 404

            fake_manager.resolve_diff_image = AsyncMock(
                side_effect=DiffImageNotFoundError("robot", 1, 3)
            )
            missing_img_resp = await client.get("/api/v1/assets/1/diff/image?v1=1&v2=3")
            assert missing_img_resp.status_code == 404
    finally:
        app.dependency_overrides.clear()
