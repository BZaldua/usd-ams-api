import os
import re
from typing import Any

from pxr import Sdf, Tf, Usd, UsdGeom, UsdUtils, UsdValidation

from config.settings import settings

_WINDOWS_ABS_PATH_RE = re.compile(r"^[a-zA-Z]:[\\/]")


def _is_local_absolute_path(asset_path: str) -> bool:
    return os.path.isabs(asset_path) or bool(_WINDOWS_ABS_PATH_RE.match(asset_path))


class UsdCore:

    @staticmethod
    def extract_metadata(file_path: str) -> dict[str, Any]:
        """Open Stage and extract Layer metadata."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"No USD file found in: {file_path}")

        layer = Sdf.Layer.FindOrOpen(file_path)
        if not layer:
            raise ValueError(f"File {file_path} is not a USD file or it is broken.")

        usd_format = layer.fileExtension

        stage = Usd.Stage.Open(layer)
        if not stage:
            raise ValueError(f"Could not open USD Stage from '{file_path}'.")

        up_axis = UsdGeom.GetStageUpAxis(stage)
        meters_per_unit = UsdGeom.GetStageMetersPerUnit(stage)

        return {
            "usd_format": usd_format,
            "up_axis": up_axis,
            "meters_per_unit": meters_per_unit,
        }

    @staticmethod
    def add_metadata(file_path: str, version_string: str, author: str) -> None:
        """Merge AMS Layer Info metadata without overwriting existing DCC metadata."""
        layer = Sdf.Layer.FindOrOpen(file_path)
        if not layer:
            raise ValueError(
                f"Could not open USD layer at '{file_path}' to inject metadata."
            )

        existing_data = dict(layer.customLayerData)
        existing_data.update({"version": version_string, "author": author})
        layer.customLayerData = existing_data

        version_tag = f"Version: {version_string}"
        if layer.comment and version_tag not in layer.comment:
            layer.comment = f"{layer.comment} | {version_tag}"
        elif not layer.comment:
            layer.comment = version_tag

        layer.Save()

    @staticmethod
    def sanity_check(file_path: str) -> list[Any]:
        """Validate OpenUSD semantics and studio pipeline rules."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"No USD file found in: {file_path}")

        try:
            stage = Usd.Stage.Open(file_path)
        except Tf.ErrorException as exc:
            raise ValueError("Critical error, USD file could not be parsed.") from exc

        if not stage:
            raise ValueError(f"File {file_path} is not a USD file or it is broken.")

        registry = UsdValidation.ValidationRegistry()
        validators = registry.GetOrLoadAllValidators()
        ctx = UsdValidation.ValidationContext(validators)
        raw_errors = ctx.Validate(stage)

        blocking_errors: list[Any] = [
            err
            for err in raw_errors
            if err.GetType() == UsdValidation.ValidationErrorType.Error
        ]

        has_missing_default_prim = any(
            "MissingDefaultPrim" in str(err.GetIdentifier()) for err in blocking_errors
        )
        if not stage.HasDefaultPrim() and not has_missing_default_prim:
            blocking_errors.append(
                {
                    "severity": "Error",
                    "rule": "DefaultPrimRequired",
                    "prim_path": None,
                    "message": "Stage must define a valid defaultPrim for asset referencing.",
                }
            )

        root_layer = stage.GetRootLayer()
        for sublayer_path in root_layer.subLayerPaths:
            if _is_local_absolute_path(sublayer_path):
                blocking_errors.append(
                    {
                        "severity": "Error",
                        "rule": "RelativeAssetPathRequired",
                        "prim_path": None,
                        "message": f"Sublayer uses a non-portable absolute path: '{sublayer_path}'.",
                    }
                )

        for prim in stage.TraverseAll():
            if prim.HasAuthoredReferences():
                refs = prim.GetMetadata("references")
                if refs:
                    for ref in refs.GetAddedOrExplicitItems():
                        if ref.assetPath and _is_local_absolute_path(ref.assetPath):
                            blocking_errors.append(
                                {
                                    "severity": "Error",
                                    "rule": "RelativeAssetPathRequired",
                                    "prim_path": str(prim.GetPath()),
                                    "message": f"Reference uses a non-portable absolute path: '{ref.assetPath}'.",
                                }
                            )
            if prim.HasAuthoredPayloads():
                payloads = prim.GetMetadata("payload")
                if payloads:
                    for payload in payloads.GetAddedOrExplicitItems():
                        if payload.assetPath and _is_local_absolute_path(
                            payload.assetPath
                        ):
                            blocking_errors.append(
                                {
                                    "severity": "Error",
                                    "rule": "RelativeAssetPathRequired",
                                    "prim_path": str(prim.GetPath()),
                                    "message": f"Payload uses a non-portable absolute path: '{payload.assetPath}'.",
                                }
                            )

        return blocking_errors

    @staticmethod
    def create_master(
        asset_name: str,
        components: dict[str, str],
        output_dir: str,
        up_axis: str = "Y",
        meters_per_unit: float = 1.0,
    ) -> str:
        """Create a deterministic master USD assembly with proper LIVRPS layer ordering."""
        os.makedirs(output_dir, exist_ok=True)
        master_usd_path = os.path.join(output_dir, f"{asset_name}.usda")
        if os.path.exists(master_usd_path):
            os.remove(master_usd_path)

        stage = Usd.Stage.CreateNew(master_usd_path)
        UsdGeom.SetStageUpAxis(stage, up_axis)
        UsdGeom.SetStageMetersPerUnit(stage, meters_per_unit)

        root_prim_name = (
            asset_name if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", asset_name) else f"_{asset_name}"
        )
        root_prim = stage.DefinePrim(f"/{root_prim_name}", "Xform")
        stage.SetDefaultPrim(root_prim)

        strength_order = settings.LAYER_STRENGTH_ORDER
        ordered_depts = sorted(
            components.keys(),
            key=lambda dept: (
                strength_order.index(dept) if dept in strength_order else len(strength_order),
                dept,
            ),
        )

        root_layer = stage.GetRootLayer()
        asset_prefix = f"assets/{asset_name}/"
        for dept in ordered_depts:
            storage_key = components[dept]
            relative_path = (
                f"./{storage_key[len(asset_prefix):]}"
                if storage_key.startswith(asset_prefix)
                else storage_key
            )
            root_layer.subLayerPaths.append(relative_path)

        root_layer.Save()
        return master_usd_path

    @staticmethod
    def create_usdz_package(master_usd_path: str, usdz_output_path: str) -> str:
        """Package a master USD file and its relative dependencies into a self-contained USDZ."""
        if os.path.exists(usdz_output_path):
            os.remove(usdz_output_path)

        success = UsdUtils.CreateNewUsdzPackage(
            Sdf.AssetPath(master_usd_path), usdz_output_path
        )
        if not success or not os.path.exists(usdz_output_path):
            raise ValueError(
                f"Failed to create self-contained USDZ package from '{master_usd_path}'."
            )
        return usdz_output_path
