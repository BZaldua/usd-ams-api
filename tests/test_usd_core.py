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


@pytest.mark.parametrize(
    "dept_file",
    ["model.usda", "model_damaged.usda", "rig.usda", "lookdev.usda", "lookdev_night.usda", "model_proxy.usdc"],
)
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
    assert set(deps) == {
        "./rig/cube_rig_v001.usda",
        "./lookdev/cube_lookdev_v001.usda",
        "./model/cube_model_v001.usda",
    }

    # Verify LoadNone keeps stage valid with component ModelAPI metadata
    stage = Usd.Stage.Open(master_path, Usd.Stage.LoadNone)
    default_prim = stage.GetDefaultPrim()
    assert default_prim.IsValid()
    assert default_prim.GetName() == "cube"
    assert Usd.ModelAPI(default_prim).GetKind() == Kind.Tokens.component

    # Package as USDZ and verify composed model + rig + lookdev resolve under /cube/render
    usdz_path = str(tmp_path / "cube.usdz")
    UsdCore.create_usdz_package(master_path, usdz_path)
    usdz_stage = Usd.Stage.Open(usdz_path)
    prim_paths = [str(p.GetPath()) for p in usdz_stage.Traverse()]
    assert "/cube/render/Geom/Body_Geo" in prim_paths
    assert "/cube/render/Rig_Skel" in prim_paths
    assert "/cube/render/Materials/Cube_Mat" in prim_paths

    # Verify MaterialBindingAPI resolves cleanly onto meshes inside /cube/render
    geom_prim = usdz_stage.GetPrimAtPath("/cube/render/Geom")
    bound_mat, _ = UsdShade.MaterialBindingAPI(geom_prim).ComputeBoundMaterial()
    assert str(bound_mat.GetPath()) == "/cube/render/Materials/Cube_Mat"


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
    assert "/hero_bot/render/Geom/Base_Geo" in prim_paths
    assert "/hero_bot/render/Geom/Body_Geo" in prim_paths
    assert "/hero_bot/render/Geom/Head_Geo" in prim_paths
    assert "/hero_bot/render/Geom/Shoulder_L_Geo" in prim_paths
    assert "/hero_bot/render/Geom/Shoulder_R_Geo" in prim_paths
    assert "/hero_bot/render/Geom/Antenna_Geo" in prim_paths
    assert "/hero_bot/render/Materials/Robot_Mat/AlbedoTex" in prim_paths

    skel = UsdSkel.Skeleton.Get(composed, "/hero_bot/render/Rig_Skel")
    assert skel.GetJointsAttr().Get() == [
        "Root_Jnt",
        "Root_Jnt/Torso_Jnt",
        "Root_Jnt/Torso_Jnt/Head_Jnt",
    ]


def test_master_variant_sets_proxy_load_none_and_extents_hint(tmp_path: Path):
    def_model_dir = tmp_path / "model" / "variants" / "default" / "v001"
    dmg_model_dir = tmp_path / "model" / "variants" / "damaged" / "v001"
    def_ld_dir = tmp_path / "lookdev" / "variants" / "default" / "v001"
    night_ld_dir = tmp_path / "lookdev" / "variants" / "night" / "v001"
    (def_ld_dir / "textures").mkdir(parents=True)
    def_model_dir.mkdir(parents=True)
    dmg_model_dir.mkdir(parents=True)
    night_ld_dir.mkdir(parents=True)

    shutil.copy(PORTFOLIO_ASSET_DIR / "model.usda", def_model_dir / "hero_bot_model_default_v001.usda")
    shutil.copy(PORTFOLIO_ASSET_DIR / "model_proxy.usdc", def_model_dir / "hero_bot_model_default_v001_proxy.usdc")
    shutil.copy(PORTFOLIO_ASSET_DIR / "model_damaged.usda", dmg_model_dir / "hero_bot_model_damaged_v001.usda")
    shutil.copy(PORTFOLIO_ASSET_DIR / "lookdev.usda", def_ld_dir / "hero_bot_lookdev_default_v001.usda")
    shutil.copy(PORTFOLIO_ASSET_DIR / "textures" / "albedo.png", def_ld_dir / "textures" / "albedo.png")
    shutil.copy(PORTFOLIO_ASSET_DIR / "lookdev_night.usda", night_ld_dir / "hero_bot_lookdev_night_v001.usda")

    master_path = UsdCore.create_master(
        asset_name="hero_bot",
        components={},
        output_dir=str(tmp_path),
        master_version_str="v001",
        variant_components={
            "model": {
                "default": "assets/hero_bot/model/variants/default/v001/hero_bot_model_default_v001.usda",
                "damaged": "assets/hero_bot/model/variants/damaged/v001/hero_bot_model_damaged_v001.usda",
            },
            "lookdev": {
                "default": "assets/hero_bot/lookdev/variants/default/v001/hero_bot_lookdev_default_v001.usda",
                "night": "assets/hero_bot/lookdev/variants/night/v001/hero_bot_lookdev_night_v001.usda",
            },
        },
        proxy_components={
            "default": "assets/hero_bot/model/variants/default/v001/hero_bot_model_default_v001_proxy.usdc",
        },
    )

    # 1. Verify VariantSets geo and shading exist with default selection
    stage_all = Usd.Stage.Open(master_path)
    root = stage_all.GetDefaultPrim()
    vsets = root.GetVariantSets()
    assert vsets.HasVariantSet("geo")
    assert vsets.HasVariantSet("shading")
    geo_vset = vsets.GetVariantSet("geo")
    shading_vset = vsets.GetVariantSet("shading")
    assert set(geo_vset.GetVariantNames()) == {"default", "damaged"}
    assert set(shading_vset.GetVariantNames()) == {"default", "night"}
    assert geo_vset.GetVariantSelection() == "default"
    assert shading_vset.GetVariantSelection() == "default"

    # 2. Verify LoadNone keeps proxy loaded while render payload stays unloaded
    stage_none = Usd.Stage.Open(master_path, load=Usd.Stage.LoadNone)
    render_prim_none = stage_none.GetPrimAtPath("/hero_bot/render")
    proxy_prim_none = stage_none.GetPrimAtPath("/hero_bot/proxy")
    assert render_prim_none.IsValid()
    assert proxy_prim_none.IsValid()
    assert UsdGeom.Imageable(render_prim_none).GetPurposeAttr().Get() == UsdGeom.Tokens.render
    assert UsdGeom.Imageable(proxy_prim_none).GetPurposeAttr().Get() == UsdGeom.Tokens.proxy
    assert render_prim_none.IsLoaded() is False
    assert proxy_prim_none.IsLoaded() is True
    assert stage_none.GetPrimAtPath("/hero_bot/proxy/Geom/Proxy_Box").IsValid()

    # 3. Verify extentsHint is authored and covers BOTH default and wider damaged variants
    extents_hint = UsdGeom.ModelAPI(root).GetExtentsHint()
    assert extents_hint is not None
    assert len(extents_hint) >= 4
    # Purpose order: [default, render, proxy] -> render is indices 2 (min) and 3 (max)
    render_min, render_max = extents_hint[2], extents_hint[3]
    # damaged has Debris_Geo reaching x=-0.92, z=0.62; default has Antenna_Geo reaching y=1.98
    assert render_min[0] <= -0.91
    assert render_max[1] >= 1.97
    assert render_max[2] >= 0.61

    # 4. Verify UsdShade MaterialBindingAPI resolves when switching variants
    shading_vset.SetVariantSelection("night")
    geom_prim = stage_all.GetPrimAtPath("/hero_bot/render/Geom")
    night_mat, _ = UsdShade.MaterialBindingAPI(geom_prim).ComputeBoundMaterial()
    assert str(night_mat.GetPath()) == "/hero_bot/render/Materials/Robot_Night_Mat"

    # 5. Verify diff_stages applies variant selections
    diff_variants = UsdCore.diff_stages(master_path, master_path, variant_selections={"geo": "damaged", "shading": "night"})
    assert diff_variants["geometry"]["vertices_delta"] == 0

    # 6. Verify UsdUtils.ComputeAllDependencies & extract_master_dependencies include all variants + proxy
    extracted = UsdCore.extract_master_dependencies(master_path)
    assert any("default_v001.usda" in p for p in extracted)
    assert any("damaged_v001.usda" in p for p in extracted)
    assert any("default_v001_proxy.usdc" in p for p in extracted)
    assert any("lookdev_night_v001.usda" in p for p in extracted)
