"""Render deterministic QA stills in headless Blender 5.3: Cycles on CPU, fixed seed, samples and lights.

Run it through run_art3d.py, which also builds the contact sheet (Blender builds may lack Pillow).
Evaluated meshes are copied into a new scene, so nothing in the source scene's render setup matters.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True

from blender_validate import LOD_RE, export_objects, load_source, script_args, sha256_file, write_json  # noqa: E402
from glb_check import ENGINE_ONLY_SUFFIXES, godot_suffix  # noqa: E402

SCHEMA = "ftw.art3d.render.v1"
LOOK = "AgX - Medium High Contrast"
FIT_MARGIN = 1.05
REFERENCE_HEIGHT = 1.8
# Direction from the subject to the camera; Blender's front view looks along +Y.
ANGLES = {
    "front": (0, -1, 0),
    "right": (1, 0, 0),
    "back": (0, 1, 0),
    "left": (-1, 0, 0),
    "top": (0, 0, 1),
    "three_quarter": (1, -1, 0.7),
}
PASSES = ("beauty", "clay", "wire")


def _material(name: str, color: tuple[float, float, float], emission: bool = False) -> Any:
    mat = bpy.data.materials.new(name)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out = nodes.new("ShaderNodeOutputMaterial")
    shader = nodes.new("ShaderNodeEmission" if emission else "ShaderNodeBsdfDiffuse")
    shader.inputs["Color"].default_value = (*color, 1)
    links.new(shader.outputs[0], out.inputs["Surface"])
    return mat


def _strip_metadata(path: Path) -> None:
    """Cycles always writes its render time into PNG text chunks; drop them so equal pixels hash equal."""
    data = path.read_bytes()
    kept, at = [data[:8]], 8
    while at < len(data):
        end = at + 12 + int.from_bytes(data[at : at + 4], "big")
        if data[at + 4 : at + 8] not in (b"tEXt", b"zTXt", b"iTXt", b"tIME", b"eXIf"):
            kept.append(data[at:end])
        at = end
    path.write_bytes(b"".join(kept))


def _subject() -> list[tuple[str, Any, Any]]:
    """(name, evaluated mesh copy, world matrix) for everything Godot would draw at LOD0."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    out = []
    for obj in export_objects():
        lod = LOD_RE.match(obj.name)
        if obj.type != "MESH" or godot_suffix(obj.name) in ENGINE_ONLY_SUFFIXES or (lod and lod.group(2) != "0"):
            continue
        evaluated = obj.evaluated_get(depsgraph)
        mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=depsgraph)
        if len(mesh.polygons):
            out.append((obj.name, mesh, obj.matrix_world.copy()))
    if not out:
        raise RuntimeError("no visible mesh to render")
    return out


def _sphere(points: list[Vector]) -> tuple[Vector, float]:
    low = Vector(min(p[i] for p in points) for i in range(3))
    high = Vector(max(p[i] for p in points) for i in range(3))
    center = (low + high) / 2
    return center, max((p - center).length for p in points) or 0.5


def _reference(scene: Any, points: list[Vector], mat: Any) -> tuple[Any, list[Vector]]:
    """A 1.8 m tall post standing on the subject's floor, clear of its +X side."""
    x = max(p.x for p in points) + 0.4
    y = (max(p.y for p in points) + min(p.y for p in points)) / 2
    floor = min(p.z for p in points)
    half = 0.15
    corners = [Vector((x + sx * half, y + sy * half, floor + z)) for z in (0, REFERENCE_HEIGHT) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    mesh = bpy.data.meshes.new("QA_Reference")
    faces = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    mesh.from_pydata(corners, [], faces)
    mesh.materials.append(mat)
    obj = bpy.data.objects.new("QA_Reference", mesh)
    scene.collection.objects.link(obj)
    return obj, corners


def _scene(size: int, samples: int, seed: int) -> Any:
    scene = bpy.data.scenes.new("QA")
    render = scene.render
    render.engine = "CYCLES"
    cycles = scene.cycles
    cycles.device = "CPU"
    cycles.samples = samples
    cycles.seed = seed
    cycles.use_animated_seed = False
    cycles.use_adaptive_sampling = False
    cycles.use_denoising = False
    render.resolution_x = render.resolution_y = size
    render.resolution_percentage = 100
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGB"
    render.image_settings.color_depth = "8"
    scene.display_settings.display_device = "sRGB"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = LOOK
    scene.view_settings.exposure = 0
    scene.view_settings.gamma = 1

    world = bpy.data.worlds.new("QA")
    background = world.node_tree.nodes.get("Background") or world.node_tree.nodes.new("ShaderNodeBackground")
    background.inputs["Color"].default_value = (0.18, 0.19, 0.21, 1)
    scene.world = world
    for name, energy, direction in (("Key", 3.0, (1, -1, 1.4)), ("Fill", 1.0, (-1.5, -0.6, 0.5)), ("Rim", 2.0, (-0.4, 1.2, 1))):
        light = bpy.data.lights.new(f"QA_{name}", "SUN")
        light.energy = energy
        light.angle = 0.1
        lamp = bpy.data.objects.new(f"QA_{name}", light)
        lamp.rotation_euler = Vector(direction).to_track_quat("Z", "Y").to_euler()
        scene.collection.objects.link(lamp)
    camera = bpy.data.objects.new("QA_Camera", bpy.data.cameras.new("QA_Camera"))
    camera.data.lens = 50
    scene.collection.objects.link(camera)
    scene.camera = camera
    return scene


def _aim(camera: Any, center: Vector, radius: float, direction: tuple[float, float, float]) -> None:
    """Fit the bounding sphere: distance = radius / sin(fov / 2)."""
    ray = Vector(direction).normalized()
    distance = radius / math.sin(camera.data.angle / 2) * FIT_MARGIN
    camera.location = center + ray * distance
    camera.rotation_euler = ray.to_track_quat("Z", "Y").to_euler()
    camera.data.clip_start = max((distance - radius) * 0.5, 1e-4)
    camera.data.clip_end = distance + radius * 4


def render_all(source: str, out: Path, size: int, samples: int, seed: int, angles: list[str], passes: list[str]) -> dict[str, Any]:
    subject = _subject()
    points = [matrix @ v.co for _, mesh, matrix in subject for v in mesh.vertices]
    center, radius = _sphere(points)
    scene = _scene(size, samples, seed)
    clay, dark = _material("QA_Clay", (0.55, 0.53, 0.5)), _material("QA_Dark", (0.05, 0.055, 0.065))
    lines = _material("QA_Lines", (0.2, 0.9, 0.6), emission=True)

    solids, wires = [], []
    for name, mesh, matrix in subject:
        if not mesh.materials:
            mesh.materials.append(clay)
        solid = bpy.data.objects.new(f"QA_{name}", mesh)
        solid.matrix_world = matrix
        scene.collection.objects.link(solid)
        solids.append(solid)
        wire_mesh = mesh.copy()
        wire_mesh.materials.clear()
        wire_mesh.materials.append(lines)
        wire = bpy.data.objects.new(f"QA_{name}_wire", wire_mesh)
        wire.matrix_world = matrix
        scene.collection.objects.link(wire)
        modifier = wire.modifiers.new("Wireframe", "WIREFRAME")
        modifier.thickness = radius * 0.006
        modifier.offset = 1
        modifier.use_even_offset = False
        modifier.use_replace = True
        wires.append(wire)
    reference, corners = _reference(scene, points, clay)

    # A view-layer override would also paint the wire object, so swap materials on the solids instead.
    originals = [list(o.data.materials) for o in solids]

    def paint(override: Any | None) -> None:
        for obj, mats in zip(solids, originals):
            for i, original in enumerate(mats):
                obj.data.materials[i] = override or original or clay

    images = []

    def shoot(view: str, pass_name: str) -> None:
        paint({"beauty": None, "clay": clay, "wire": dark}[pass_name])
        for wire in wires:
            wire.hide_render = pass_name != "wire"
        reference.hide_render = view != "scale"
        path = out / f"{view}_{pass_name}.png"
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True, scene=scene.name)
        _strip_metadata(path)
        images.append({"file": path.name, "view": view, "pass": pass_name, "sha256": sha256_file(path)})

    for pass_name in passes:
        for view in angles:
            _aim(scene.camera, center, radius, ANGLES[view])
            shoot(view, pass_name)
    _aim(scene.camera, *_sphere(points + corners), ANGLES["front"])
    shoot("scale", "beauty")

    return {
        "schema": SCHEMA,
        "blender": bpy.app.version_string,
        "source": Path(source).name,
        "source_sha256": sha256_file(source),
        "engine": "CYCLES",
        "device": "CPU",
        "samples": samples,
        "seed": seed,
        "size": size,
        "look": LOOK,
        "bounds": {"center": [round(c, 5) for c in center], "radius": round(radius, 5)},
        "scale_reference_m": REFERENCE_HEIGHT,
        "images": images,
    }


def main() -> int:
    parser = argparse.ArgumentParser(prog="blender_render_qa.py")
    parser.add_argument("source")
    parser.add_argument("--out", required=True, type=Path, help="output folder")
    parser.add_argument("--size", type=int, default=512)
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--angles", nargs="+", choices=tuple(ANGLES), default=list(ANGLES))
    parser.add_argument("--passes", nargs="+", choices=PASSES, default=list(PASSES))
    args = parser.parse_args(script_args())
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    load_source(args.source)
    write_json(out / "manifest.json", render_all(args.source, out, args.size, args.samples, args.seed, args.angles, args.passes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
