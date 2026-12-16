import hashlib
import math
import os
import posixpath
import re
from typing import Any

from pxr import Kind, Sdf, Tf, Usd, UsdGeom, UsdUtils, UsdValidation

from config.settings import settings

_WINDOWS_ABS_PATH_RE = re.compile(r"^[a-zA-Z]:[\\/]")


def _is_local_absolute_path(asset_path: str) -> bool:
    return (
        os.path.isabs(asset_path)
        or posixpath.isabs(asset_path)
        or bool(_WINDOWS_ABS_PATH_RE.match(asset_path))
    )


class UsdCore:

    @staticmethod
    def compute_sha256(file_path: str) -> str:
        """Compute SHA-256 hex digest for integrity verification and deduplication."""
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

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
        meters_per_unit = float(UsdGeom.GetStageMetersPerUnit(stage))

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
        """Validate OpenUSD semantics and studio pipeline standards."""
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

        if settings.STRICT_STAGE_METRICS:
            up_axis = UsdGeom.GetStageUpAxis(stage)
            if up_axis != settings.STUDIO_UP_AXIS:
                blocking_errors.append(
                    {
                        "severity": "Error",
                        "rule": "StudioUpAxisMismatch",
                        "prim_path": None,
                        "message": (
                            f"Stage upAxis '{up_axis}' does not match studio standard "
                            f"'{settings.STUDIO_UP_AXIS}'."
                        ),
                    }
                )

            meters_per_unit = float(UsdGeom.GetStageMetersPerUnit(stage))
            if not math.isclose(
                meters_per_unit, settings.STUDIO_METERS_PER_UNIT, rel_tol=1e-4
            ):
                blocking_errors.append(
                    {
                        "severity": "Error",
                        "rule": "StudioMetersPerUnitMismatch",
                        "prim_path": None,
                        "message": (
                            f"Stage metersPerUnit '{meters_per_unit}' does not match "
                            f"studio standard '{settings.STUDIO_METERS_PER_UNIT}'."
                        ),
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
                    all_refs = (
                        list(refs.explicitItems)
                        + list(refs.prependedItems)
                        + list(refs.appendedItems)
                        + list(refs.addedItems)
                    )
                    for ref in all_refs:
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
                    all_payloads = (
                        list(payloads.explicitItems)
                        + list(payloads.prependedItems)
                        + list(payloads.appendedItems)
                        + list(payloads.addedItems)
                    )
                    for payload in all_payloads:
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

            for attr in prim.GetAttributes():
                type_name = attr.GetTypeName()
                if type_name not in (
                    Sdf.ValueTypeNames.Asset,
                    Sdf.ValueTypeNames.AssetArray,
                ):
                    continue
                val = attr.Get()
                if val is None:
                    continue
                asset_paths = [val] if isinstance(val, Sdf.AssetPath) else list(val)
                for ap in asset_paths:
                    if ap.path and _is_local_absolute_path(ap.path):
                        blocking_errors.append(
                            {
                                "severity": "Error",
                                "rule": "RelativeAssetPathRequired",
                                "prim_path": str(attr.GetPath()),
                                "message": f"Attribute asset path uses a non-portable absolute path: '{ap.path}'.",
                            }
                        )

        return blocking_errors

    @staticmethod
    def create_master(
        asset_name: str,
        components: dict[str, str],
        output_dir: str,
        master_version_str: str = "v001",
        up_axis: str = "Y",
        meters_per_unit: float = 1.0,
    ) -> str:
        """
        Create an immutable OpenUSD Component Assembly master file.
        Uses Kind='component', ModelAPI assetInfo, Payload for heavy 'model'
        geometry (enabling LoadNone in Layout), and LIVRPS-ordered References
        for downstream department overrides.
        """
        os.makedirs(output_dir, exist_ok=True)
        master_filename = f"{asset_name}_master_{master_version_str}.usda"
        master_usd_path = os.path.join(output_dir, master_filename)
        if os.path.exists(master_usd_path):
            os.remove(master_usd_path)

        stage = Usd.Stage.CreateNew(master_usd_path)
        UsdGeom.SetStageUpAxis(stage, up_axis)
        UsdGeom.SetStageMetersPerUnit(stage, meters_per_unit)

        root_prim_name = (
            asset_name
            if re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", asset_name)
            else f"_{asset_name}"
        )
        root_prim = stage.DefinePrim(f"/{root_prim_name}", "Xform")
        stage.SetDefaultPrim(root_prim)

        model_api = Usd.ModelAPI(root_prim)
        model_api.SetKind(Kind.Tokens.component)
        model_api.SetAssetName(asset_name)
        model_api.SetAssetIdentifier(Sdf.AssetPath(f"./{master_filename}"))
        model_api.SetAssetVersion(master_version_str)

        strength_order = settings.LAYER_STRENGTH_ORDER
        ordered_depts = sorted(
            components.keys(),
            key=lambda dept: (
                strength_order.index(dept)
                if dept in strength_order
                else len(strength_order),
                dept,
            ),
        )

        asset_prefix = f"assets/{asset_name}/"
        for dept in ordered_depts:
            storage_key = components[dept]
            relative_path = (
                f"./{storage_key[len(asset_prefix):]}"
                if storage_key.startswith(asset_prefix)
                else storage_key
            )
            if dept == "model":
                root_prim.GetPayloads().AddPayload(relative_path)
            else:
                root_prim.GetReferences().AddReference(relative_path)

        stage.GetRootLayer().Save()
        return master_usd_path

    @staticmethod
    def extract_master_dependencies(master_file_path: str) -> list[str]:
        """Inspect a master USD layer directly (without opening remote deps) to list relative component paths."""
        layer = Sdf.Layer.FindOrOpen(master_file_path)
        if not layer:
            raise ValueError(f"Could not open master USD layer at '{master_file_path}'.")

        paths: list[str] = []
        seen: set[str] = set()

        for sub_path in layer.subLayerPaths:
            if sub_path and sub_path not in seen:
                seen.add(sub_path)
                paths.append(sub_path)

        for prim_spec in layer.rootPrims:
            all_refs = (
                list(prim_spec.referenceList.explicitItems)
                + list(prim_spec.referenceList.prependedItems)
                + list(prim_spec.referenceList.appendedItems)
                + list(prim_spec.referenceList.addedItems)
            )
            for ref in all_refs:
                if ref.assetPath and ref.assetPath not in seen:
                    seen.add(ref.assetPath)
                    paths.append(ref.assetPath)
            all_payloads = (
                list(prim_spec.payloadList.explicitItems)
                + list(prim_spec.payloadList.prependedItems)
                + list(prim_spec.payloadList.appendedItems)
                + list(prim_spec.payloadList.addedItems)
            )
            for payload in all_payloads:
                if payload.assetPath and payload.assetPath not in seen:
                    seen.add(payload.assetPath)
                    paths.append(payload.assetPath)

        return paths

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
