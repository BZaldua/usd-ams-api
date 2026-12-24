import hashlib
import math
import os
import posixpath
import re
from typing import Any

from pxr import Kind, Sdf, Tf, Usd, UsdGeom, UsdUtils, UsdValidation

from config.settings import settings

_WINDOWS_ABS_PATH_RE = re.compile(r"^[a-zA-Z]:[\\/]")
_VALID_PRIM_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _is_local_absolute_path(asset_path: str) -> bool:
    """Return True if asset_path is an absolute POSIX, Windows, or UNC filesystem path."""
    return (
        os.path.isabs(asset_path)
        or posixpath.isabs(asset_path)
        or bool(_WINDOWS_ABS_PATH_RE.match(asset_path))
    )


def _pipeline_error(
    rule: str, message: str, prim_path: str | None = None
) -> dict[str, Any]:
    return {
        "severity": "Error",
        "rule": rule,
        "prim_path": prim_path,
        "message": message,
    }


def _iter_list_op_items(list_op: Any) -> list[Any]:
    """Collect all items from an Sdf ListOp across explicit, prepended, appended, and added slots."""
    if not list_op:
        return []
    return (
        list(list_op.explicitItems)
        + list(list_op.prependedItems)
        + list(list_op.appendedItems)
        + list(list_op.addedItems)
    )


def _extract_attr_asset_paths(attr: Usd.Attribute) -> list[Sdf.AssetPath]:
    """Extract default or earliest-sample Sdf.AssetPath values from an asset attribute."""
    if attr.GetTypeName() not in (
        Sdf.ValueTypeNames.Asset,
        Sdf.ValueTypeNames.AssetArray,
    ):
        return []

    value = attr.Get()
    if value is None and attr.GetNumTimeSamples() > 0:
        value = attr.Get(Usd.TimeCode.EarliestTime())
    if value is None:
        return []

    return [value] if isinstance(value, Sdf.AssetPath) else list(value)


def _open_stage_checked(file_path: str) -> Usd.Stage:
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"No USD file found in: {file_path}")

    try:
        stage = Usd.Stage.Open(file_path)
    except Tf.ErrorException as exc:
        raise ValueError("Critical error, USD file could not be parsed.") from exc

    if not stage:
        raise ValueError(f"File {file_path} is not a USD file or it is broken.")
    return stage


def _check_default_prim(
    stage: Usd.Stage, existing_errors: list[Any]
) -> list[dict[str, Any]]:
    already_reported = any(
        "MissingDefaultPrim" in str(err.GetIdentifier()) for err in existing_errors
    )
    if stage.HasDefaultPrim() or already_reported:
        return []
    return [
        _pipeline_error(
            "DefaultPrimRequired",
            "Stage must define a valid defaultPrim for asset referencing.",
        )
    ]


def _check_stage_metrics(stage: Usd.Stage) -> list[dict[str, Any]]:
    if not settings.STRICT_STAGE_METRICS:
        return []

    findings: list[dict[str, Any]] = []
    up_axis = UsdGeom.GetStageUpAxis(stage)
    if up_axis != settings.STUDIO_UP_AXIS:
        findings.append(
            _pipeline_error(
                "StudioUpAxisMismatch",
                f"Stage upAxis '{up_axis}' does not match studio standard '{settings.STUDIO_UP_AXIS}'.",
            )
        )

    meters_per_unit = float(UsdGeom.GetStageMetersPerUnit(stage))
    if not math.isclose(
        meters_per_unit, settings.STUDIO_METERS_PER_UNIT, rel_tol=1e-4
    ):
        findings.append(
            _pipeline_error(
                "StudioMetersPerUnitMismatch",
                f"Stage metersPerUnit '{meters_per_unit}' does not match studio standard '{settings.STUDIO_METERS_PER_UNIT}'.",
            )
        )
    return findings


def _check_prim_asset_paths(prim: Usd.Prim) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    prim_path = str(prim.GetPath())

    for kind_label, meta_key in (("Reference", "references"), ("Payload", "payload")):
        list_op = prim.GetMetadata(meta_key) if prim.HasAuthoredMetadata(meta_key) else None
        for item in _iter_list_op_items(list_op):
            if item.assetPath and _is_local_absolute_path(item.assetPath):
                findings.append(
                    _pipeline_error(
                        "RelativeAssetPathRequired",
                        f"{kind_label} uses a non-portable absolute path: '{item.assetPath}'.",
                        prim_path=prim_path,
                    )
                )

    for attr in prim.GetAttributes():
        for asset_path in _extract_attr_asset_paths(attr):
            if asset_path.path and _is_local_absolute_path(asset_path.path):
                findings.append(
                    _pipeline_error(
                        "RelativeAssetPathRequired",
                        f"Attribute asset path uses a non-portable absolute path: '{asset_path.path}'.",
                        prim_path=str(attr.GetPath()),
                    )
                )
    return findings


def _check_non_portable_paths(stage: Usd.Stage) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for sublayer_path in stage.GetRootLayer().subLayerPaths:
        if _is_local_absolute_path(sublayer_path):
            findings.append(
                _pipeline_error(
                    "RelativeAssetPathRequired",
                    f"Sublayer uses a non-portable absolute path: '{sublayer_path}'.",
                )
            )

    for prim in stage.TraverseAll():
        findings.extend(_check_prim_asset_paths(prim))
    return findings


class UsdCore:
    """OpenUSD layer inspection, validation, metadata, and packaging operations."""

    @staticmethod
    def compute_sha256(file_path: str) -> str:
        """Compute SHA-256 hex digest for integrity verification and deduplication."""
        hasher = hashlib.sha256()
        with open(file_path, "rb") as file_obj:
            while chunk := file_obj.read(65536):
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

        stage = Usd.Stage.Open(layer)
        if not stage:
            raise ValueError(f"Could not open USD Stage from '{file_path}'.")

        return {
            "usd_format": layer.fileExtension,
            "up_axis": UsdGeom.GetStageUpAxis(stage),
            "meters_per_unit": float(UsdGeom.GetStageMetersPerUnit(stage)),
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
        stage = _open_stage_checked(file_path)

        registry = UsdValidation.ValidationRegistry()
        validators = registry.GetOrLoadAllValidators()
        ctx = UsdValidation.ValidationContext(validators)

        blocking_errors: list[Any] = [
            err
            for err in ctx.Validate(stage)
            if err.GetType() == UsdValidation.ValidationErrorType.Error
        ]
        blocking_errors.extend(_check_default_prim(stage, blocking_errors))
        blocking_errors.extend(_check_stage_metrics(stage))
        blocking_errors.extend(_check_non_portable_paths(stage))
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
        Uses Kind='component', ModelAPI assetInfo, Payload for 'model' geometry,
        and LIVRPS-ordered References for downstream department overrides.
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
            asset_name if _VALID_PRIM_NAME_RE.match(asset_name) else f"_{asset_name}"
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
        """Inspect a master USD layer directly to list relative component paths in order."""
        layer = Sdf.Layer.FindOrOpen(master_file_path)
        if not layer:
            raise ValueError(
                f"Could not open master USD layer at '{master_file_path}'."
            )

        paths: list[str] = []
        seen: set[str] = set()

        def _append_unique(asset_path: str) -> None:
            if asset_path and asset_path not in seen:
                seen.add(asset_path)
                paths.append(asset_path)

        for sub_path in layer.subLayerPaths:
            _append_unique(sub_path)

        for prim_spec in layer.rootPrims:
            for ref in _iter_list_op_items(prim_spec.referenceList):
                _append_unique(ref.assetPath)
            for payload in _iter_list_op_items(prim_spec.payloadList):
                _append_unique(payload.assetPath)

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
