import shutil
from pathlib import Path

from pxr import Kind, Sdf, Usd, UsdGeom, UsdShade

from src.exceptions import UsdValidationError
from src.usd.core import UsdCore

RESOURCES_DIR = Path(__file__).resolve().parent.parent / "resources"


def test_extract_metadata_and_sanity_check_valid_asset():
    valid_file = str(RESOURCES_DIR / "mesa_madera.usda")
    meta = UsdCore.extract_metadata(valid_file)
    assert meta["usd_format"] == "usda"
    assert meta["up_axis"] == "Y"
    assert meta["meters_per_unit"] == 1.0

    errors = UsdCore.sanity_check(valid_file)
    assert errors == []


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
    shutil.copy(RESOURCES_DIR / "mesa_madera.usda", usd_copy)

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
    model_dir.mkdir()
    rig_dir.mkdir()

    shutil.copy(RESOURCES_DIR / "mesa_madera.usda", model_dir / "mesa_madera_model_v001.usda")
    shutil.copy(RESOURCES_DIR / "mesa_madera.usda", rig_dir / "mesa_madera_rig_v001.usda")

    master_path = UsdCore.create_master(
        asset_name="mesa_madera",
        components={
            "model": "assets/mesa_madera/model/mesa_madera_model_v001.usda",
            "rig": "assets/mesa_madera/rig/mesa_madera_rig_v001.usda",
        },
        output_dir=str(tmp_path),
        master_version_str="v001",
        up_axis="Y",
        meters_per_unit=1.0,
    )

    deps = UsdCore.extract_master_dependencies(master_path)
    assert deps == [
        "./rig/mesa_madera_rig_v001.usda",
        "./model/mesa_madera_model_v001.usda",
    ]

    # Verify LoadNone keeps stage valid with component ModelAPI metadata
    stage = Usd.Stage.Open(master_path, Usd.Stage.LoadNone)
    default_prim = stage.GetDefaultPrim()
    assert default_prim.IsValid()
    assert default_prim.GetName() == "mesa_madera"
    model_api = Usd.ModelAPI(default_prim)
    assert model_api.GetKind() == Kind.Tokens.component

    # Package as USDZ and verify composed geometry resolves under /mesa_madera
    usdz_path = str(tmp_path / "mesa_madera.usdz")
    UsdCore.create_usdz_package(master_path, usdz_path)
    usdz_stage = Usd.Stage.Open(usdz_path)
    prim_paths = [str(p.GetPath()) for p in usdz_stage.Traverse()]
    assert "/mesa_madera/Tablero" in prim_paths
    assert "/mesa_madera/Patas/Pata_FI" in prim_paths
