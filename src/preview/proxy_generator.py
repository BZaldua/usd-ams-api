"""Headless Blender proxy mesh generator (.usdc) for OpenUSD Layout performance.

This module serves a dual purpose:
1. Imported by the AMS application/worker: exposes `ProxyGeneratorProtocol` and
   `BlenderProxyGenerator` (safe to import without `bpy` installed).
2. Executed directly inside Blender headless:
   `blender --background --factory-startup --python src/preview/proxy_generator.py -- --input-usd ... --output-usd ... --ratio 0.15`
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Protocol

_SCRIPT_PATH = Path(__file__).resolve()


class ProxyGeneratorProtocol(Protocol):
    """Interface decoupling proxy mesh generation from specific DCC tools."""

    def generate_proxy(
        self,
        input_usd_path: str,
        output_proxy_path: str,
        ratio: float | None = None,
    ) -> str:
        """Decimate input USD geometry and export a lightweight binary .usdc proxy."""
        ...


class BlenderProxyGenerator(ProxyGeneratorProtocol):
    """Headless Blender CLI generator producing decimated .usdc proxy geometry."""

    def __init__(
        self,
        blender_executable: str | None = None,
        decimate_ratio: float | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        from config.settings import settings

        self.blender_executable = blender_executable or settings.BLENDER_EXECUTABLE
        self.decimate_ratio = (
            decimate_ratio
            if decimate_ratio is not None
            else settings.PROXY_DECIMATE_RATIO
        )
        self.timeout_seconds = timeout_seconds or settings.BLENDER_TIMEOUT_SECONDS

    def generate_proxy(
        self,
        input_usd_path: str,
        output_proxy_path: str,
        ratio: float | None = None,
    ) -> str:
        """Run Blender headless to decimate all MESH prims and export binary .usdc."""
        blender_bin = self._resolve_blender_binary()
        if not Path(input_usd_path).exists():
            raise FileNotFoundError(
                f"Input USD file not found for proxy generation: '{input_usd_path}'."
            )

        effective_ratio = max(
            0.01, min(1.0, float(self.decimate_ratio if ratio is None else ratio))
        )
        output_path = Path(output_proxy_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        cmd = self._build_blender_command(
            blender_bin, input_usd_path, str(output_path), effective_ratio
        )
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"Blender proxy generation failed (exit={result.returncode}): "
                f"{result.stderr.strip() or result.stdout.strip()}"
            )
        if not output_path.exists():
            raise RuntimeError(
                f"Blender completed without writing proxy USD file '{output_path}'."
            )
        return str(output_path)

    def _resolve_blender_binary(self) -> str:
        resolved = shutil.which(self.blender_executable)
        if resolved:
            return resolved
        candidate = Path(self.blender_executable)
        if candidate.is_file():
            return str(candidate)
        raise RuntimeError(
            f"Blender executable '{self.blender_executable}' not found on PATH."
        )

    def _build_blender_command(
        self,
        blender_bin: str,
        input_usd_path: str,
        output_proxy_path: str,
        ratio: float,
    ) -> list[str]:
        return [
            blender_bin,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(_SCRIPT_PATH),
            "--",
            "--input-usd",
            input_usd_path,
            "--output-usd",
            output_proxy_path,
            "--ratio",
            f"{ratio:.4f}",
        ]


def _parse_blender_args() -> argparse.Namespace:
    argv = sys.argv
    script_args = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser(
        description="Decimate a USD model layer into a lightweight binary .usdc proxy."
    )
    parser.add_argument("--input-usd", required=True)
    parser.add_argument("--output-usd", required=True)
    parser.add_argument("--ratio", type=float, default=0.15)
    return parser.parse_args(script_args)


def _run_blender_proxy_decimation() -> None:
    import bpy

    args = _parse_blender_args()
    ratio = max(0.01, min(1.0, float(args.ratio)))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.wm.usd_import(filepath=args.input_usd, import_materials=False)
    except TypeError:
        bpy.ops.wm.usd_import(filepath=args.input_usd)

    mesh_objects = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    bpy.ops.object.select_all(action="DESELECT")

    for obj in mesh_objects:
        if len(obj.data.polygons) <= 4:
            continue
        mod = obj.modifiers.new(name="AMS_ProxyDecimate", type="DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = ratio
        mod.use_collapse_triangulate = False

        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.modifier_apply(modifier=mod.name)
        obj.select_set(False)

    Path(args.output_usd).parent.mkdir(parents=True, exist_ok=True)
    try:
        bpy.ops.wm.usd_export(
            filepath=args.output_usd,
            selected_objects_only=False,
            export_materials=False,
            export_normals=True,
            export_uvmaps=False,
        )
    except TypeError:
        bpy.ops.wm.usd_export(filepath=args.output_usd, selected_objects_only=False)


if __name__ == "__main__":
    _run_blender_proxy_decimation()
