"""Headless Blender script to import an OpenUSD master assembly and render turntable frames."""

import argparse
import math
import os
import sys

import bpy
from mathutils import Vector


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    script_args = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser(description="Render USD turntable PNG frames.")
    parser.add_argument("--usd-path", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--frames", type=int, default=24)
    parser.add_argument("--res-x", type=int, default=512)
    parser.add_argument("--res-y", type=int, default=512)
    parser.add_argument("--engine", default="BLENDER_EEVEE_NEXT")
    return parser.parse_args(script_args)


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _import_usd(usd_path: str) -> None:
    try:
        bpy.ops.wm.usd_import(filepath=usd_path, import_materials=True)
    except TypeError:
        bpy.ops.wm.usd_import(filepath=usd_path)


def _compute_scene_bounds() -> tuple[Vector, float]:
    geom_types = {"MESH", "CURVE", "SURFACE", "META", "FONT"}
    targets = [obj for obj in bpy.context.scene.objects if obj.type in geom_types]
    if not targets:
        targets = [
            obj
            for obj in bpy.context.scene.objects
            if obj.type not in {"CAMERA", "LIGHT", "EMPTY"}
        ]

    if not targets:
        return Vector((0.0, 0.0, 0.0)), 1.0

    min_co = Vector((float("inf"), float("inf"), float("inf")))
    max_co = Vector((float("-inf"), float("-inf"), float("-inf")))

    for obj in targets:
        for corner in obj.bound_box:
            world_pt = obj.matrix_world @ Vector(corner)
            min_co.x = min(min_co.x, world_pt.x)
            min_co.y = min(min_co.y, world_pt.y)
            min_co.z = min(min_co.z, world_pt.z)
            max_co.x = max(max_co.x, world_pt.x)
            max_co.y = max(max_co.y, world_pt.y)
            max_co.z = max(max_co.z, world_pt.z)

    center = (min_co + max_co) * 0.5
    radius = max((max_co - min_co).length * 0.5, 0.25)
    return center, radius


def _setup_world() -> None:
    world = bpy.data.worlds.new("StudioPreviewWorld")
    bpy.context.scene.world = world
    world.use_nodes = True
    bg_node = world.node_tree.nodes.get("Background")
    if bg_node:
        bg_node.inputs[0].default_value = (0.14, 0.14, 0.16, 1.0)
        bg_node.inputs[1].default_value = 0.8


def _add_area_light(
    name: str,
    location: Vector,
    target: Vector,
    energy: float,
    size: float,
    color: tuple[float, float, float],
) -> None:
    light_data = bpy.data.lights.new(name=name, type="AREA")
    light_data.energy = energy
    light_data.size = size
    light_data.color = color

    light_obj = bpy.data.objects.new(name=name, object_data=light_data)
    bpy.context.scene.collection.objects.link(light_obj)
    light_obj.location = location

    direction = target - location
    light_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _setup_studio_lighting(center: Vector, radius: float) -> None:
    dist = radius * 3.0
    base_energy = 120.0 * (radius**2)
    _add_area_light(
        "KeyLight",
        center + Vector((dist * 0.85, -dist * 0.9, dist * 0.95)),
        center,
        energy=base_energy,
        size=radius * 1.5,
        color=(1.0, 0.97, 0.93),
    )
    _add_area_light(
        "FillLight",
        center + Vector((-dist * 0.95, -dist * 0.65, dist * 0.35)),
        center,
        energy=base_energy * 0.45,
        size=radius * 2.2,
        color=(0.82, 0.9, 1.0),
    )
    _add_area_light(
        "RimLight",
        center + Vector((0.0, dist * 1.1, dist * 0.8)),
        center,
        energy=base_energy * 0.75,
        size=radius * 1.6,
        color=(0.95, 0.98, 1.0),
    )


def _set_linear_interpolation(obj: bpy.types.Object) -> None:
    anim_data = obj.animation_data
    if not anim_data or not anim_data.action:
        return

    action = anim_data.action
    fcurves = getattr(action, "fcurves", None)
    if fcurves is not None:
        for fcurve in fcurves:
            for kp in fcurve.keyframe_points:
                kp.interpolation = "LINEAR"
        return

    # Blender 4.4+ / 5.0 slotted actions support
    for layer in getattr(action, "layers", []):
        for strip in getattr(layer, "strips", []):
            for bag in getattr(strip, "channelbags", []):
                for fcurve in getattr(bag, "fcurves", []):
                    for kp in fcurve.keyframe_points:
                        kp.interpolation = "LINEAR"


def _setup_turntable_camera(center: Vector, radius: float, frames: int) -> None:
    pivot = bpy.data.objects.new("TurntablePivot", None)
    bpy.context.scene.collection.objects.link(pivot)
    pivot.location = center

    cam_data = bpy.data.cameras.new("TurntableCamera")
    cam_data.lens = 50.0
    cam_data.clip_start = max(radius * 0.01, 0.01)
    cam_data.clip_end = max(radius * 100.0, 1000.0)

    cam_obj = bpy.data.objects.new("TurntableCamera", cam_data)
    bpy.context.scene.collection.objects.link(cam_obj)
    bpy.context.scene.camera = cam_obj

    fov = cam_data.angle
    cam_dist = (radius / math.tan(fov * 0.5)) * 1.55
    cam_obj.location = center + Vector((0.0, -cam_dist * 0.92, cam_dist * 0.42))

    track = cam_obj.constraints.new(type="TRACK_TO")
    track.target = pivot
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"

    cam_obj.parent = pivot
    cam_obj.matrix_parent_inverse = pivot.matrix_world.inverted()

    pivot.rotation_euler = (0.0, 0.0, 0.0)
    pivot.keyframe_insert(data_path="rotation_euler", index=2, frame=1)
    pivot.rotation_euler = (0.0, 0.0, 2.0 * math.pi)
    pivot.keyframe_insert(data_path="rotation_euler", index=2, frame=frames + 1)
    _set_linear_interpolation(pivot)


def _select_render_engine(preferred: str) -> str:
    scene = bpy.context.scene
    for candidate in (preferred, "BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = candidate
            return candidate
        except TypeError:
            continue
    return scene.render.engine


def _configure_render(args: argparse.Namespace) -> None:
    scene = bpy.context.scene
    engine = _select_render_engine(args.engine)
    if engine == "CYCLES":
        scene.cycles.samples = 16
        scene.cycles.use_denoising = True

    scene.render.resolution_x = args.res_x
    scene.render.resolution_y = args.res_y
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.frame_start = 1
    scene.frame_end = args.frames


def _render_frames(output_dir: str, frames: int) -> None:
    os.makedirs(output_dir, exist_ok=True)
    scene = bpy.context.scene
    for frame_idx in range(1, frames + 1):
        scene.frame_set(frame_idx)
        scene.render.filepath = os.path.join(output_dir, f"frame_{frame_idx:04d}.png")
        bpy.ops.render.render(write_still=True)


def main() -> None:
    args = _parse_args()
    _clear_scene()
    _import_usd(args.usd_path)
    center, radius = _compute_scene_bounds()
    _setup_world()
    _setup_studio_lighting(center, radius)
    _setup_turntable_camera(center, radius, args.frames)
    _configure_render(args)
    _render_frames(args.output_dir, args.frames)


if __name__ == "__main__":
    main()
