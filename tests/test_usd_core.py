import shutil
from pathlib import Path

import pytest
from pxr import Kind, Sdf, Usd, UsdGeom, UsdShade, UsdSkel

from src.exceptions import UsdValidationError
from src.usd.core import UsdCore

RESOURCES_DIR = Path(__file__).resolve().parent.parent / "resources"
PORTFOLIO_ASSET_DIR = RESOURCES_DIR / "asset"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def test_extract_metadata_and_sanity_check_valid_fixture():
    valid_file = str(FIXTURES_DIR / "cube_model.usda")
    meta = UsdCore.extract_metadata(valid_file)
    assert meta["usd_format"] == "usda"
    assert meta["up_axis"] == "Y"
    assert meta["meters_per_unit"] == 1.0

    assert UsdCore.sanity_check(valid_file) == []


@pytest.mark.parametrize("dept_file", ["model.usda", "rig.usda", "lookdev.usda"])
def test_portfolio_asset_layers_pass_sanity_check(dept_file: str):
    layer_path = str(PORTFOLIO_ASSET_DIR / dept_file)
    assert UsdCore.sanity_check(layer_path) == []


def test_sanity_check_rejects_missing_default_prim():
    invalid_file = str(RESOURCES_DIR / "invalid.usda")
    errors = UsdCore.sanity_check(invalid_file)
    parsed = UsdValidationError(errors).errors
    assert len(parsed) >= 1
    assert any("MissingDefaultPrim" in e["rule"] for e in parsed)


def test_sanity_check_rejects_absolute_texture_and_reference_paths(tmp_path: Path):
    usd_file = tmp_path / "bad_paths.usda"
    stage = Usd.Stage.CreateNew(str(usd_file))
    UsdGeom.SetStageUpAxis(stage, "Y")
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    root = stage.DefinePrim("/PropBox", "Xform")
    stage.SetDefaultPrim(root)

    ref_prim = stage.DefinePrim("/PropBox/Child", "Xform")
    ref_prim.GetReferences().AddReference("C:/Users/artist/Desktop/local_mesh.usda")

    shader = UsdShade.Shader.Define(stage, "/PropBox/Mat/Tex")
    shader.CreateIdAttr("UsdUVTexture")
    shader.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(
        Sdf.AssetPath("/Users/artist/textures/albedo.exr")
    )
    stage.GetRootLayer().Save()

    errors = UsdCore.sanity_check(str(usd_file))
    parsed = UsdValidationError(errors).errors
    rules = [e["rule"] for e in parsed]
    assert rules.count("RelativeAssetPathRequired") == 2


def test_sanity_check_rejects_studio_metric_mismatch(tmp_path: Path):
    usd_file = tmp_path / "wrong_axis.usda"
    stage = Usd.Stage.CreateNew(str(usd_file))
    UsdGeom.SetStageUpAxis(stage, "Z")
    UsdGeom.SetStageMetersPerUnit(stage, 0.01)
    root = stage.DefinePrim("/PropBox", "Xform")
    stage.SetDefaultPrim(root)
    stage.GetRootLayer().Save()

    errors = UsdCore.sanity_check(str(usd_file))
    parsed = UsdValidationError(errors).errors
    rules = {e["rule"] for e in parsed}
    assert "StudioUpAxisMismatch" in rules
    assert "StudioMetersPerUnitMismatch" in rules


def test_add_metadata_preserves_existing_dcc_layer_data(tmp_path: Path):
    usd_copy = tmp_path / "asset.usda"
    shutil.copy(FIXTURES_DIR / "cube_model.usda", usd_copy)

    layer = Sdf.Layer.FindOrOpen(str(usd_copy))
    layer.customLayerData = {"dcc": "maya_2026", "fps": 24}
    layer.comment = "Initial sculpt"
    layer.Save()

    UsdCore.add_metadata(str(usd_copy), "v003", "John Doe")

    updated = Sdf.Layer.FindOrOpen(str(usd_copy))
    assert updated.customLayerData["dcc"] == "maya_2026"
    assert updated.customLayerData["fps"] == 24
    assert updated.customLayerData["version"] == "v003"
    assert updated.customLayerData["author"] == "John Doe"
    assert "Initial sculpt" in updated.comment
    assert "Version: v003" in updated.comment


def test_create_master_component_assembly_and_usdz_packaging(tmp_path: Path):
    model_dir = tmp_path / "model"
    rig_dir = tmp_path / "rig"
    lookdev_dir = tmp_path / "lookdev"
    (lookdev_dir / "textures").mkdir(parents=True)
    model_dir.mkdir()
    rig_dir.mkdir()

    shutil.copy(FIXTURES_DIR / "cube_model.usda", model_dir / "cube_model_v001.usda")
    shutil.copy(FIXTURES_DIR / "cube_rig.usda", rig_dir / "cube_rig_v001.usda")
    shutil.copy(FIXTURES_DIR / "cube_lookdev.usda", lookdev_dir / "cube_lookdev_v001.usda")
    shutil.copy(FIXTURES_DIR / "textures" / "albedo.png", lookdev_dir / "textures" / "albedo.png")

    master_path = UsdCore.create_master(
        asset_name="cube",
        components={
            "model": "assets/cube/model/cube_model_v001.usda",
            "rig": "assets/cube/rig/cube_rig_v001.usda",
            "lookdev": "assets/cube/lookdev/cube_lookdev_v001.usda",
        },
        output_dir=str(tmp_path),
        master_version_str="v001",
        up_axis="Y",
        meters_per_unit=1.0,
    )

    deps = UsdCore.extract_master_dependencies(master_path)
    assert deps == [
        "./rig/cube_rig_v001.usda",
        "./lookdev/cube_lookdev_v001.usda",
        "./model/cube_model_v001.usda",
    ]

    # Verify LoadNone keeps stage valid with component ModelAPI metadata
    stage = Usd.Stage.Open(master_path, Usd.Stage.LoadNone)
    default_prim = stage.GetDefaultPrim()
    assert default_prim.IsValid()
    assert default_prim.GetName() == "cube"
    assert Usd.ModelAPI(default_prim).GetKind() == Kind.Tokens.component

    # Package as USDZ and verify composed model + rig + lookdev resolve under /cube
    usdz_path = str(tmp_path / "cube.usdz")
    UsdCore.create_usdz_package(master_path, usdz_path)
    usdz_stage = Usd.Stage.Open(usdz_path)
    prim_paths = [str(p.GetPath()) for p in usdz_stage.Traverse()]
    assert "/cube/Geom/Body_Geo" in prim_paths
    assert "/cube/Rig_Skel" in prim_paths
    assert "/cube/Materials/Cube_Mat" in prim_paths


def test_portfolio_asset_full_composition_and_usdz_packaging(tmp_path: Path):
    model_dir = tmp_path / "model"
    rig_dir = tmp_path / "rig"
    lookdev_dir = tmp_path / "lookdev"
    (lookdev_dir / "textures").mkdir(parents=True)
    model_dir.mkdir()
    rig_dir.mkdir()

    shutil.copy(PORTFOLIO_ASSET_DIR / "model.usda", model_dir / "hero_bot_model_v001.usda")
    shutil.copy(PORTFOLIO_ASSET_DIR / "rig.usda", rig_dir / "hero_bot_rig_v001.usda")
    shutil.copy(PORTFOLIO_ASSET_DIR / "lookdev.usda", lookdev_dir / "hero_bot_lookdev_v001.usda")
    shutil.copy(
        PORTFOLIO_ASSET_DIR / "textures" / "albedo.png",
        lookdev_dir / "textures" / "albedo.png",
    )

    master_path = UsdCore.create_master(
        asset_name="hero_bot",
        components={
            "model": "assets/hero_bot/model/hero_bot_model_v001.usda",
            "rig": "assets/hero_bot/rig/hero_bot_rig_v001.usda",
            "lookdev": "assets/hero_bot/lookdev/hero_bot_lookdev_v001.usda",
        },
        output_dir=str(tmp_path),
        master_version_str="v001",
    )

    usdz_path = str(tmp_path / "hero_bot.usdz")
    UsdCore.create_usdz_package(master_path, usdz_path)

    composed = Usd.Stage.Open(usdz_path)
    prim_paths = {str(p.GetPath()) for p in composed.Traverse()}
    assert "/hero_bot/Geom/Base_Geo" in prim_paths
    assert "/hero_bot/Geom/Body_Geo" in prim_paths
    assert "/hero_bot/Geom/Head_Geo" in prim_paths
    assert "/hero_bot/Geom/Shoulder_L_Geo" in prim_paths
    assert "/hero_bot/Geom/Shoulder_R_Geo" in prim_paths
    assert "/hero_bot/Geom/Antenna_Geo" in prim_paths
    assert "/hero_bot/Materials/Robot_Mat/AlbedoTex" in prim_paths

    skel = UsdSkel.Skeleton.Get(composed, "/hero_bot/Rig_Skel")
    assert skel.GetJointsAttr().Get() == [
        "Root_Jnt",
        "Root_Jnt/Torso_Jnt",
        "Root_Jnt/Torso_Jnt/Head_Jnt",
    ]
