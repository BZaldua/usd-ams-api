import hashlib
import math
import os
import posixpath
import re
from pathlib import Path
from typing import Any

from pxr import Gf, Kind, Sdf, Tf, Usd, UsdGeom, UsdShade, UsdUtils, UsdValidation, Vt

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


def _normalize_display_path(raw_path: str, staging_root: Path) -> str:
    """Convert resolved local staging paths into portable POSIX relative paths."""
    if not raw_path:
        return raw_path

    candidate = raw_path.replace("\\", "/")
    root_str = str(staging_root.resolve()).replace("\\", "/")
    try:
        resolved = str(Path(raw_path).resolve()).replace("\\", "/")
        if resolved.startswith(root_str + "/"):
            return "./" + resolved[len(root_str) + 1 :]
        if resolved == root_str:
            return "."
    except OSError:
        pass

    if candidate.startswith(root_str + "/"):
        return "./" + candidate[len(root_str) + 1 :]
    return candidate


def _resolve_relative_to_layer(layer: Sdf.Layer, authored_path: str) -> str:
    """Resolve an authored asset path against its introducing Sdf.Layer."""
    if not authored_path:
        return ""
    return layer.ComputeAbsolutePath(authored_path) or authored_path


def _extract_prim_spec_arcs(
    layer: Sdf.Layer,
    prim_spec: Sdf.PrimSpec,
    arcs: list[dict[str, Any]],
    variant_context: str | None = None,
) -> None:
    """Recursively collect references, payloads, asset attributes, and VariantSet arcs."""
    prim_path = str(prim_spec.path)

    for ref in _iter_list_op_items(prim_spec.referenceList):
        if ref.assetPath:
            arcs.append(
                {
                    "authored_path": ref.assetPath,
                    "resolved_path": _resolve_relative_to_layer(layer, ref.assetPath),
                    "arc_type": "reference",
                    "prim_path": prim_path,
                    "variant_context": variant_context,
                }
            )

    for payload in _iter_list_op_items(prim_spec.payloadList):
        if payload.assetPath:
            arcs.append(
                {
                    "authored_path": payload.assetPath,
                    "resolved_path": _resolve_relative_to_layer(
                        layer, payload.assetPath
                    ),
                    "arc_type": "payload",
                    "prim_path": prim_path,
                    "variant_context": variant_context,
                }
            )

    for prop in prim_spec.properties:
        if not isinstance(prop, Sdf.AttributeSpec):
            continue
        if prop.typeName not in (
            Sdf.ValueTypeNames.Asset,
            Sdf.ValueTypeNames.AssetArray,
        ):
            continue
        default_val = prop.default
        if default_val is None:
            continue
        values = (
            [default_val] if isinstance(default_val, Sdf.AssetPath) else list(default_val)
        )
        for asset_path in values:
            if not asset_path or not asset_path.path:
                continue
            resolved = asset_path.resolvedPath or _resolve_relative_to_layer(
                layer, asset_path.path
            )
            arcs.append(
                {
                    "authored_path": asset_path.path,
                    "resolved_path": resolved,
                    "arc_type": "asset_attr",
                    "prim_path": f"{prim_path}.{prop.name}",
                    "variant_context": variant_context,
                }
            )

    for child_spec in prim_spec.nameChildren:
        _extract_prim_spec_arcs(layer, child_spec, arcs, variant_context=variant_context)

    for vset_spec in prim_spec.variantSets.values():
        for variant_spec in vset_spec.variants.values():
            token = f"{vset_spec.name}:{variant_spec.name}"
            next_context = f"{variant_context}/{token}" if variant_context else token
            _extract_prim_spec_arcs(
                layer,
                variant_spec.primSpec,
                arcs,
                variant_context=next_context,
            )


def _extract_layer_arcs(layer: Sdf.Layer) -> list[dict[str, Any]]:
    """Extract ordered composition and attribute asset arcs directly from an Sdf.Layer."""
    arcs: list[dict[str, Any]] = []
    for sub_path in layer.subLayerPaths:
        if sub_path:
            arcs.append(
                {
                    "authored_path": sub_path,
                    "resolved_path": _resolve_relative_to_layer(layer, sub_path),
                    "arc_type": "sublayer",
                    "prim_path": None,
                    "variant_context": None,
                }
            )

    for root_prim in layer.rootPrims:
        _extract_prim_spec_arcs(layer, root_prim, arcs)

    return arcs


def _to_relative_asset_path(asset_name: str, storage_key: str) -> str:
    asset_prefix = f"assets/{asset_name}/"
    return (
        f"./{storage_key[len(asset_prefix):]}"
        if storage_key.startswith(asset_prefix)
        else storage_key
    )


def _ordered_variant_names(variant_names: list[str]) -> list[str]:
    default_name = settings.DEFAULT_VARIANT_NAME
    return sorted(
        variant_names,
        key=lambda name: (0 if name == default_name else 1, name),
    )


def _compute_extents_hint_across_variants(
    root_prim: Usd.Prim,
    geo_vset: Usd.VariantSet | None,
    geo_variant_names: list[str],
    output_dir: str,
    rel_paths_to_check: list[str],
) -> None:
    """Compute and author UsdGeom.ModelAPI extentsHint covering all geo variants."""
    any_local_exists = any(
        os.path.exists(os.path.join(output_dir, rel.removeprefix("./")))
        for rel in rel_paths_to_check
    )
    if not any_local_exists:
        return

    purposes = [
        UsdGeom.Tokens.default_,
        UsdGeom.Tokens.render,
        UsdGeom.Tokens.proxy,
    ]
    bbox_cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), purposes)
    model_api = UsdGeom.ModelAPI(root_prim)

    def _merge_hint_array(
        accum: list[Gf.Vec3f] | None, current: list[Gf.Vec3f]
    ) -> list[Gf.Vec3f]:
        if accum is None:
            return [Gf.Vec3f(v) for v in current]
        merged: list[Gf.Vec3f] = []
        for idx in range(0, min(len(accum), len(current)), 2):
            acc_lo, acc_hi = accum[idx], accum[idx + 1]
            cur_lo, cur_hi = current[idx], current[idx + 1]
            acc_valid = (
                acc_lo[0] <= acc_hi[0]
                and acc_lo[1] <= acc_hi[1]
                and acc_lo[2] <= acc_hi[2]
            )
            cur_valid = (
                cur_lo[0] <= cur_hi[0]
                and cur_lo[1] <= cur_hi[1]
                and cur_lo[2] <= cur_hi[2]
            )
            if acc_valid and cur_valid:
                merged.append(
                    Gf.Vec3f(
                        min(acc_lo[0], cur_lo[0]),
                        min(acc_lo[1], cur_lo[1]),
                        min(acc_lo[2], cur_lo[2]),
                    )
                )
                merged.append(
                    Gf.Vec3f(
                        max(acc_hi[0], cur_hi[0]),
                        max(acc_hi[1], cur_hi[1]),
                        max(acc_hi[2], cur_hi[2]),
                    )
                )
            elif cur_valid:
                merged.extend([Gf.Vec3f(cur_lo), Gf.Vec3f(cur_hi)])
            else:
                merged.extend([Gf.Vec3f(acc_lo), Gf.Vec3f(acc_hi)])
        return merged

    if geo_vset is not None and geo_variant_names:
        original_selection = geo_vset.GetVariantSelection()
        merged_hints: list[Gf.Vec3f] | None = None
        try:
            for variant_name in geo_variant_names:
                geo_vset.SetVariantSelection(variant_name)
                bbox_cache.Clear()
                hints = list(model_api.ComputeExtentsHint(bbox_cache))
                if hints:
                    merged_hints = _merge_hint_array(merged_hints, hints)
        finally:
            if original_selection:
                geo_vset.SetVariantSelection(original_selection)
        if merged_hints:
            model_api.SetExtentsHint(Vt.Vec3fArray(merged_hints))
    else:
        hints = model_api.ComputeExtentsHint(bbox_cache)
        if hints:
            model_api.SetExtentsHint(hints)


def _apply_variant_selections(
    stage: Usd.Stage, variant_selections: dict[str, str] | None
) -> None:
    """Apply requested VariantSet selections on the stage defaultPrim."""
    if not variant_selections:
        return
    default_prim = stage.GetDefaultPrim()
    if not default_prim or not default_prim.IsValid():
        return
    vsets = default_prim.GetVariantSets()
    for vset_name, variant_name in variant_selections.items():
        if not vsets.HasVariantSet(vset_name):
            continue
        vset = vsets.GetVariantSet(vset_name)
        if variant_name not in vset.GetVariantNames():
            available = ", ".join(vset.GetVariantNames())
            raise ValueError(
                f"Variant '{variant_name}' does not exist in VariantSet '{vset_name}'. "
                f"Available variants: {available}."
            )
        vset.SetVariantSelection(variant_name)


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
        variant_components: dict[str, dict[str, str]] | None = None,
        proxy_components: dict[str, str] | None = None,
    ) -> str:
        """
        Create an immutable OpenUSD Component Assembly master file.
        Uses Kind='component', ModelAPI assetInfo, VariantSets ('geo', 'shading'),
        Payload for high-res 'render' geometry, always-loaded Reference for 'proxy',
        LIVRPS-ordered References for downstream overrides, and precomputed extentsHint.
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

        dept_variant_sets = settings.DEPARTMENT_VARIANT_SETS
        default_variant = settings.DEFAULT_VARIANT_NAME
        resolved_variants: dict[str, dict[str, str]] = {}
        if variant_components is not None:
            for dept, mapping in variant_components.items():
                if mapping:
                    resolved_variants[dept] = dict(mapping)
        else:
            for dept, storage_key in components.items():
                if dept in dept_variant_sets:
                    resolved_variants[dept] = {default_variant: storage_key}

        proxies = dict(proxy_components or {})
        rel_paths_for_extents: list[str] = []
        geo_vset: Usd.VariantSet | None = None
        geo_variant_names: list[str] = []
        has_render_scope = False

        # Author VariantSets in deterministic order (model -> geo first, then lookdev -> shading)
        variant_depts = [
            dept for dept in ("model", "lookdev") if dept in resolved_variants
        ] + [
            dept
            for dept in sorted(resolved_variants)
            if dept not in ("model", "lookdev") and dept in dept_variant_sets
        ]

        for dept in variant_depts:
            vset_name = dept_variant_sets[dept]
            variants_map = resolved_variants[dept]
            ordered_names = _ordered_variant_names(list(variants_map.keys()))
            if not ordered_names:
                continue

            vset = root_prim.GetVariantSets().AddVariantSet(vset_name)
            for vname in ordered_names:
                vset.AddVariant(vname)
                vset.SetVariantSelection(vname)
                rel_path = _to_relative_asset_path(asset_name, variants_map[vname])
                with vset.GetVariantEditContext():
                    if dept == "model":
                        has_render_scope = True
                        render_prim = stage.DefinePrim(
                            f"/{root_prim_name}/render", "Xform"
                        )
                        UsdGeom.Imageable(render_prim).CreatePurposeAttr(
                            UsdGeom.Tokens.render
                        )
                        render_prim.GetPayloads().AddPayload(rel_path)
                        rel_paths_for_extents.append(rel_path)

                        proxy_key = proxies.get(vname)
                        if proxy_key:
                            proxy_rel = _to_relative_asset_path(asset_name, proxy_key)
                            proxy_prim = stage.DefinePrim(
                                f"/{root_prim_name}/proxy", "Xform"
                            )
                            UsdGeom.Imageable(proxy_prim).CreatePurposeAttr(
                                UsdGeom.Tokens.proxy
                            )
                            proxy_prim.GetReferences().AddReference(proxy_rel)
                            rel_paths_for_extents.append(proxy_rel)
                    else:
                        # Downstream variant sets (e.g., lookdev -> shading) target /root/render
                        # so authored MaterialBindingAPI paths compose over the high-res geometry.
                        target_prim = stage.OverridePrim(f"/{root_prim_name}/render")
                        target_prim.GetReferences().AddReference(rel_path)

            selected = (
                default_variant if default_variant in ordered_names else ordered_names[0]
            )
            vset.SetVariantSelection(selected)
            if dept == "model":
                geo_vset = vset
                geo_variant_names = ordered_names

        # Author non-variant department references in LIVRPS strength order
        strength_order = settings.LAYER_STRENGTH_ORDER
        non_variant_depts = [
            dept
            for dept in components.keys()
            if dept not in dept_variant_sets and dept not in resolved_variants
        ]
        ordered_non_variant_depts = sorted(
            non_variant_depts,
            key=lambda dept: (
                strength_order.index(dept)
                if dept in strength_order
                else len(strength_order),
                dept,
            ),
        )
        for dept in ordered_non_variant_depts:
            rel_path = _to_relative_asset_path(asset_name, components[dept])
            if has_render_scope:
                target_prim = stage.OverridePrim(f"/{root_prim_name}/render")
            else:
                target_prim = root_prim
            target_prim.GetReferences().AddReference(rel_path)

        _compute_extents_hint_across_variants(
            root_prim=root_prim,
            geo_vset=geo_vset,
            geo_variant_names=geo_variant_names,
            output_dir=output_dir,
            rel_paths_to_check=rel_paths_for_extents,
        )

        stage.GetRootLayer().Save()
        return master_usd_path

    @staticmethod
    def create_variant_override_layer(
        master_usd_path: str,
        output_usd_path: str,
        variant_selections: dict[str, str],
    ) -> str:
        """Create a lightweight wrapper USDA layer applying VariantSet selections for rendering."""
        base_stage = _open_stage_checked(master_usd_path)
        default_prim = base_stage.GetDefaultPrim()
        if not default_prim or not default_prim.IsValid():
            raise ValueError(f"Master stage '{master_usd_path}' has no defaultPrim.")

        if os.path.exists(output_usd_path):
            os.remove(output_usd_path)

        override_stage = Usd.Stage.CreateNew(output_usd_path)
        UsdGeom.SetStageUpAxis(override_stage, UsdGeom.GetStageUpAxis(base_stage))
        UsdGeom.SetStageMetersPerUnit(
            override_stage, UsdGeom.GetStageMetersPerUnit(base_stage)
        )
        override_stage.GetRootLayer().subLayerPaths = [
            os.path.abspath(master_usd_path).replace("\\", "/")
        ]
        prim_override = override_stage.OverridePrim(default_prim.GetPath())
        override_stage.SetDefaultPrim(prim_override)
        _apply_variant_selections(override_stage, variant_selections)
        override_stage.GetRootLayer().Save()
        return output_usd_path

    @staticmethod
    def extract_master_dependencies(master_file_path: str) -> list[str]:
        """Inspect a master USD layer directly (including all VariantSets) to list relative paths."""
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

        def _walk_prim_spec(prim_spec: Sdf.PrimSpec) -> None:
            for ref in _iter_list_op_items(prim_spec.referenceList):
                _append_unique(ref.assetPath)
            for payload in _iter_list_op_items(prim_spec.payloadList):
                _append_unique(payload.assetPath)
            for child in prim_spec.nameChildren:
                _walk_prim_spec(child)
            for vset in prim_spec.variantSets.values():
                for variant in vset.variants.values():
                    _walk_prim_spec(variant.primSpec)

        for sub_path in layer.subLayerPaths:
            _append_unique(sub_path)

        for prim_spec in layer.rootPrims:
            _walk_prim_spec(prim_spec)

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

    @staticmethod
    def extract_layer_reference_edges(file_path: str) -> list[dict[str, Any]]:
        """Extract direct Sdf.Layer arcs (sublayer, reference, payload, asset_attr) for indexing."""
        layer = Sdf.Layer.FindOrOpen(file_path)
        if not layer:
            raise ValueError(f"Could not open USD layer at '{file_path}'.")
        return [
            {
                "authored_path": arc["authored_path"],
                "arc_type": arc["arc_type"],
                "prim_path": arc["prim_path"],
            }
            for arc in _extract_layer_arcs(layer)
        ]

    @staticmethod
    def analyze_dependencies(
        root_usd_path: str,
        staging_root: str,
        missing_storage_paths: set[str] | None = None,
        include_tree: bool = True,
    ) -> dict[str, Any]:
        """
        Analyze an OpenUSD stage using UsdUtils.ComputeAllDependencies and return
        normalized layers, assets, directed edges, broken paths, and an optional
        cycle-safe, diamond-deduplicated tree in O(V + E) time.
        """
        if not os.path.exists(root_usd_path):
            raise FileNotFoundError(f"No USD file found in: {root_usd_path}")

        root_path = Path(staging_root).resolve()
        missing_set = {p.replace("\\", "/") for p in (missing_storage_paths or set())}

        layers, assets, unresolved_paths = UsdUtils.ComputeAllDependencies(
            Sdf.AssetPath(root_usd_path)
        )

        layer_map: dict[str, Sdf.Layer] = {}
        layer_display_paths: list[str] = []
        for layer in layers:
            norm = _normalize_display_path(layer.realPath, root_path)
            layer_map[norm] = layer
            if norm not in layer_display_paths:
                layer_display_paths.append(norm)

        asset_display_set = {
            _normalize_display_path(path, root_path) for path in assets
        }
        asset_display_paths = sorted(asset_display_set)
        unresolved_set = {
            _normalize_display_path(path, root_path) for path in unresolved_paths
        }

        layer_arcs_cache: dict[str, list[dict[str, Any]]] = {}
        visited_edge_layers: set[str] = set()
        expanded_tree_layers: set[str] = set()

        edges: list[dict[str, Any]] = []
        broken_paths: list[dict[str, Any]] = []
        broken_keys: set[tuple[str, str, str | None]] = set()
        has_cycles = False

        def _get_cached_arcs(norm_layer: str) -> list[dict[str, Any]]:
            if norm_layer not in layer_arcs_cache:
                layer_obj = layer_map.get(norm_layer)
                layer_arcs_cache[norm_layer] = (
                    _extract_layer_arcs(layer_obj) if layer_obj else []
                )
            return layer_arcs_cache[norm_layer]

        def _record_broken(
            source_path: str,
            authored_path: str,
            norm_path: str | None,
            arc_type: str,
            prim_path: str | None,
            reason: str,
            variant_context: str | None = None,
        ) -> None:
            key = (source_path, authored_path, prim_path)
            if key not in broken_keys:
                broken_keys.add(key)
                broken_paths.append(
                    {
                        "source_path": source_path,
                        "authored_path": authored_path,
                        "normalized_path": norm_path,
                        "arc_type": arc_type,
                        "prim_path": prim_path,
                        "variant_context": variant_context,
                        "reason": reason,
                    }
                )

        def _classify_target(
            norm_target: str, authored_path: str
        ) -> tuple[str, str, str | None]:
            if _is_local_absolute_path(authored_path):
                return "unresolved", "broken", "non_portable_path"
            if norm_target in missing_set:
                return "unresolved", "missing_in_storage", "missing_in_storage"
            if norm_target in unresolved_set:
                return "unresolved", "broken", "unresolved_usd_path"
            if norm_target in layer_map:
                return "layer", "ok", None
            if norm_target in asset_display_set:
                return "asset", "ok", None
            if "<UDIM>" in norm_target or "<udim>" in norm_target:
                prefix = norm_target.replace("<udim>", "<UDIM>").split("<UDIM>")[0]
                if any(asset.startswith(prefix) for asset in asset_display_paths):
                    return "asset", "ok", None
            return "unresolved", "broken", "unresolved_usd_path"

        def _collect_layer_edges(norm_source: str) -> None:
            if norm_source in visited_edge_layers:
                return
            visited_edge_layers.add(norm_source)
            for arc in _get_cached_arcs(norm_source):
                target_norm = _normalize_display_path(arc["resolved_path"], root_path)
                _, status, reason = _classify_target(
                    target_norm, arc["authored_path"]
                )
                edges.append(
                    {
                        "source_path": norm_source,
                        "target_path": target_norm,
                        "authored_path": arc["authored_path"],
                        "arc_type": arc["arc_type"],
                        "prim_path": arc["prim_path"],
                        "variant_context": arc.get("variant_context"),
                        "status": status,
                    }
                )
                if reason:
                    _record_broken(
                        source_path=norm_source,
                        authored_path=arc["authored_path"],
                        norm_path=target_norm,
                        arc_type=arc["arc_type"],
                        prim_path=arc["prim_path"],
                        reason=reason,
                        variant_context=arc.get("variant_context"),
                    )

        def _build_node(
            norm_path: str,
            authored_path: str | None,
            arc_type: str,
            prim_path: str | None,
            active_stack: set[str],
            variant_context: str | None = None,
        ) -> dict[str, Any]:
            nonlocal has_cycles
            if norm_path in active_stack:
                has_cycles = True
                return {
                    "path": norm_path,
                    "authored_path": authored_path,
                    "node_type": "layer",
                    "arc_type": arc_type,
                    "prim_path": prim_path,
                    "variant_context": variant_context,
                    "status": "cycle",
                    "is_shared": False,
                    "children": [],
                }

            # Diamond-DAG optimization: avoid exponentially re-expanding shared layers.
            if norm_path in expanded_tree_layers:
                return {
                    "path": norm_path,
                    "authored_path": authored_path,
                    "node_type": "layer",
                    "arc_type": arc_type,
                    "prim_path": prim_path,
                    "variant_context": variant_context,
                    "status": "ok",
                    "is_shared": True,
                    "children": [],
                }

            expanded_tree_layers.add(norm_path)
            node: dict[str, Any] = {
                "path": norm_path,
                "authored_path": authored_path,
                "node_type": "layer",
                "arc_type": arc_type,
                "prim_path": prim_path,
                "variant_context": variant_context,
                "status": "ok",
                "is_shared": False,
                "children": [],
            }
            if norm_path not in layer_map:
                return node

            next_stack = active_stack | {norm_path}
            for arc in _get_cached_arcs(norm_path):
                target_norm = _normalize_display_path(arc["resolved_path"], root_path)
                node_type, status, _ = _classify_target(
                    target_norm, arc["authored_path"]
                )
                if node_type == "layer":
                    child = _build_node(
                        target_norm,
                        arc["authored_path"],
                        arc["arc_type"],
                        arc["prim_path"],
                        next_stack,
                        variant_context=arc.get("variant_context"),
                    )
                else:
                    child = {
                        "path": target_norm,
                        "authored_path": arc["authored_path"],
                        "node_type": node_type,
                        "arc_type": arc["arc_type"],
                        "prim_path": arc["prim_path"],
                        "variant_context": arc.get("variant_context"),
                        "status": status,
                        "is_shared": False,
                        "children": [],
                    }
                node["children"].append(child)
            return node

        root_norm = _normalize_display_path(root_usd_path, root_path)
        for norm_layer in layer_display_paths:
            _collect_layer_edges(norm_layer)

        # Mark back-edges that participate in cycles while keeping edge list O(V + E)
        cycle_stack: set[str] = set()
        dfs_done: set[str] = set()
        adjacency: dict[str, list[dict[str, Any]]] = {}
        for edge in edges:
            adjacency.setdefault(edge["source_path"], []).append(edge)

        def _detect_cycles(layer_key: str) -> None:
            nonlocal has_cycles
            if layer_key in dfs_done:
                return
            cycle_stack.add(layer_key)
            for edge in adjacency.get(layer_key, []):
                target = edge["target_path"]
                if target in cycle_stack:
                    edge["status"] = "cycle"
                    has_cycles = True
                elif target in layer_map and target not in dfs_done:
                    _detect_cycles(target)
            cycle_stack.remove(layer_key)
            dfs_done.add(layer_key)

        _detect_cycles(root_norm)

        tree = (
            _build_node(root_norm, None, "root", None, set()) if include_tree else None
        )

        # Ensure unresolved paths reported only by OpenUSD (e.g., clips/variants) appear
        reported_targets = {item["normalized_path"] for item in broken_paths}
        for raw_unresolved in unresolved_paths:
            norm_u = _normalize_display_path(raw_unresolved, root_path)
            if norm_u not in reported_targets:
                _record_broken(
                    source_path=root_norm,
                    authored_path=norm_u,
                    norm_path=norm_u,
                    arc_type="reference",
                    prim_path=None,
                    reason="unresolved_usd_path",
                )

        return {
            "root_label": root_norm,
            "layers": layer_display_paths,
            "assets": asset_display_paths,
            "edges": edges,
            "broken_paths": broken_paths,
            "tree": tree,
            "has_cycles": has_cycles,
        }

    @staticmethod
    def inspect_stage_snapshot(file_path: str) -> dict[str, Any]:
        """Extract geometry metrics, prim hierarchy, materials, and bindings from a USD stage."""
        stage = _open_stage_checked(file_path)
        return _extract_stage_snapshot(stage)

    @staticmethod
    def diff_stages(
        v1_usd_path: str,
        v2_usd_path: str,
        include_tree: bool = True,
        variant_selections: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Compare two composed OpenUSD stages and report geometry, prim-tree, and material diffs."""
        stage_v1 = _open_stage_checked(v1_usd_path)
        stage_v2 = _open_stage_checked(v2_usd_path)

        _apply_variant_selections(stage_v1, variant_selections)
        _apply_variant_selections(stage_v2, variant_selections)

        snap_v1 = _extract_stage_snapshot(stage_v1)
        snap_v2 = _extract_stage_snapshot(stage_v2)

        geometry = _compute_geometry_diff(snap_v1["meshes"], snap_v2["meshes"])
        prim_tree = _compute_prim_tree_diff(
            snap_v1["prims"], snap_v2["prims"], include_tree=include_tree
        )
        materials = _compute_material_diff(
            snap_v1["materials"],
            snap_v2["materials"],
            snap_v1["material_bindings"],
            snap_v2["material_bindings"],
        )

        return {
            "geometry": geometry,
            "prim_tree": prim_tree,
            "materials": materials,
        }


def _read_attr_length(attr: Usd.Attribute) -> int:
    """Return element count for an array attribute at default time or earliest time sample."""
    if not attr or not attr.IsValid():
        return 0
    value = attr.Get(Usd.TimeCode.Default())
    if value is None:
        samples = attr.GetTimeSamples()
        if samples:
            value = attr.Get(samples[0])
    return len(value) if value is not None else 0


def _sample_mesh_counts(mesh: UsdGeom.Mesh) -> tuple[int, int]:
    """Return (vertex_count, polygon_count) for a UsdGeom.Mesh without triangulating quads."""
    vertices = _read_attr_length(mesh.GetPointsAttr())
    polygons = _read_attr_length(mesh.GetFaceVertexCountsAttr())
    return vertices, polygons


def _extract_stage_snapshot(stage: Usd.Stage) -> dict[str, Any]:
    """Traverse active prims (including instance proxies) to collect structural metadata."""
    prims: dict[str, dict[str, Any]] = {}
    meshes: dict[str, dict[str, int]] = {}
    materials: set[str] = set()
    material_bindings: dict[str, str] = {}

    for prim in stage.Traverse(Usd.TraverseInstanceProxies()):
        path = str(prim.GetPath())
        kind = Usd.ModelAPI(prim).GetKind() or None
        prims[path] = {
            "path": path,
            "name": prim.GetName(),
            "type_name": prim.GetTypeName() or "",
            "kind": kind,
        }

        if prim.IsA(UsdGeom.Mesh):
            vertices, polygons = _sample_mesh_counts(UsdGeom.Mesh(prim))
            meshes[path] = {"vertices": vertices, "polygons": polygons}

        if prim.IsA(UsdShade.Material):
            materials.add(path)

        if prim.HasAPI(UsdShade.MaterialBindingAPI):
            binding = UsdShade.MaterialBindingAPI(prim).GetDirectBinding()
            bound_path = binding.GetMaterialPath()
            if bound_path and not bound_path.isEmpty:
                material_bindings[path] = str(bound_path)

    return {
        "prims": prims,
        "meshes": meshes,
        "materials": sorted(materials),
        "material_bindings": material_bindings,
    }


def _compute_geometry_diff(
    v1_meshes: dict[str, dict[str, int]],
    v2_meshes: dict[str, dict[str, int]],
) -> dict[str, Any]:
    """Compute aggregate and per-mesh vertex/polygon deltas between two mesh maps."""
    v1_vertices = sum(m["vertices"] for m in v1_meshes.values())
    v2_vertices = sum(m["vertices"] for m in v2_meshes.values())
    v1_polygons = sum(m["polygons"] for m in v1_meshes.values())
    v2_polygons = sum(m["polygons"] for m in v2_meshes.values())

    mesh_changes: list[dict[str, Any]] = []
    for path in sorted(set(v1_meshes) | set(v2_meshes)):
        m1 = v1_meshes.get(path)
        m2 = v2_meshes.get(path)
        if m1 is None and m2 is not None:
            status = "added"
            verts_1, polys_1 = 0, 0
            verts_2, polys_2 = m2["vertices"], m2["polygons"]
        elif m2 is None and m1 is not None:
            status = "removed"
            verts_1, polys_1 = m1["vertices"], m1["polygons"]
            verts_2, polys_2 = 0, 0
        else:
            verts_1, polys_1 = m1["vertices"], m1["polygons"]
            verts_2, polys_2 = m2["vertices"], m2["polygons"]
            if verts_1 == verts_2 and polys_1 == polys_2:
                continue
            status = "modified"

        mesh_changes.append(
            {
                "prim_path": path,
                "status": status,
                "v1_vertices": verts_1,
                "v2_vertices": verts_2,
                "vertices_delta": verts_2 - verts_1,
                "v1_polygons": polys_1,
                "v2_polygons": polys_2,
                "polygons_delta": polys_2 - polys_1,
            }
        )

    return {
        "v1_vertices": v1_vertices,
        "v2_vertices": v2_vertices,
        "vertices_delta": v2_vertices - v1_vertices,
        "v1_polygons": v1_polygons,
        "v2_polygons": v2_polygons,
        "polygons_delta": v2_polygons - v1_polygons,
        "mesh_changes": mesh_changes,
    }


def _compute_prim_tree_diff(
    v1_prims: dict[str, dict[str, Any]],
    v2_prims: dict[str, dict[str, Any]],
    include_tree: bool = True,
) -> dict[str, Any]:
    """Compare flat prim maps and optionally assemble a hierarchical status-propagated tree."""
    v1_paths = set(v1_prims)
    v2_paths = set(v2_prims)

    added = [
        {
            "path": v2_prims[p]["path"],
            "type_name": v2_prims[p]["type_name"],
            "kind": v2_prims[p]["kind"],
        }
        for p in sorted(v2_paths - v1_paths)
    ]
    removed = [
        {
            "path": v1_prims[p]["path"],
            "type_name": v1_prims[p]["type_name"],
            "kind": v1_prims[p]["kind"],
        }
        for p in sorted(v1_paths - v2_paths)
    ]
    type_changed = [
        {
            "path": p,
            "v1_type": v1_prims[p]["type_name"],
            "v2_type": v2_prims[p]["type_name"],
        }
        for p in sorted(v1_paths & v2_paths)
        if v1_prims[p]["type_name"] != v2_prims[p]["type_name"]
    ]

    tree = _build_prim_diff_tree(v1_prims, v2_prims) if include_tree else None
    return {
        "v1_total_prims": len(v1_prims),
        "v2_total_prims": len(v2_prims),
        "added": added,
        "removed": removed,
        "type_changed": type_changed,
        "tree": tree,
    }


def _build_prim_diff_tree(
    v1_prims: dict[str, dict[str, Any]],
    v2_prims: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build a sorted prim-hierarchy diff rooted at '/' with ancestor modification propagation."""
    all_paths = sorted(set(v1_prims) | set(v2_prims))
    nodes: dict[str, dict[str, Any]] = {
        "/": {
            "path": "/",
            "name": "/",
            "type_name": "",
            "previous_type_name": None,
            "kind": None,
            "status": "unchanged",
            "children": [],
        }
    }

    for path in all_paths:
        p1 = v1_prims.get(path)
        p2 = v2_prims.get(path)
        if p1 is None and p2 is not None:
            status = "added"
            active = p2
            prev_type = None
        elif p2 is None and p1 is not None:
            status = "removed"
            active = p1
            prev_type = None
        elif p1["type_name"] != p2["type_name"]:
            status = "modified"
            active = p2
            prev_type = p1["type_name"]
        else:
            status = "unchanged"
            active = p2
            prev_type = None

        node = {
            "path": path,
            "name": active["name"],
            "type_name": active["type_name"],
            "previous_type_name": prev_type,
            "kind": active["kind"],
            "status": status,
            "children": [],
        }
        nodes[path] = node

        parent_path = path.rsplit("/", 1)[0] or "/"
        parent_node = nodes.get(parent_path, nodes["/"])
        parent_node["children"].append(node)

    def _propagate_status(node: dict[str, Any]) -> bool:
        descendant_changed = any(_propagate_status(child) for child in node["children"])
        node_changed = node["status"] != "unchanged"
        if descendant_changed and node["status"] == "unchanged":
            node["status"] = "modified"
        return node_changed or descendant_changed

    _propagate_status(nodes["/"])
    return nodes["/"]


def _compute_material_diff(
    v1_materials: list[str],
    v2_materials: list[str],
    v1_bindings: dict[str, str],
    v2_bindings: dict[str, str],
) -> dict[str, Any]:
    """Compare authored UsdShade.Material sets and direct material bindings."""
    set_v1 = set(v1_materials)
    set_v2 = set(v2_materials)

    binding_changes: list[dict[str, Any]] = []
    for prim_path in sorted(set(v1_bindings) | set(v2_bindings)):
        mat_1 = v1_bindings.get(prim_path)
        mat_2 = v2_bindings.get(prim_path)
        if mat_1 != mat_2:
            binding_changes.append(
                {
                    "prim_path": prim_path,
                    "v1_material": mat_1,
                    "v2_material": mat_2,
                }
            )

    return {
        "added": sorted(set_v2 - set_v1),
        "removed": sorted(set_v1 - set_v2),
        "v1_materials": sorted(set_v1),
        "v2_materials": sorted(set_v2),
        "binding_changes": binding_changes,
    }
