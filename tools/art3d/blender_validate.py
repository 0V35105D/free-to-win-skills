"""Validate a .blend or .glb inside headless Blender 5.3 and write a JSON verdict.

Run it through run_art3d.py, which supplies the required Blender flags.
Exit codes: 0 SHIP, 10 SHIP_WITH_NOTES, 20 NO_SHIP, 3 script crash.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

import bpy
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True

from glb_check import ENGINE_ONLY_SUFFIXES, MESH_NAME_SUFFIXES, godot_suffix  # noqa: E402

SCHEMA = "ftw.art3d.validate.v1"
EXIT_CODES = {"SHIP": 0, "SHIP_WITH_NOTES": 10, "NO_SHIP": 20}
LOD_RE = re.compile(r"^(.*)_LOD(\d+)$")
NUMBERED_RE = re.compile(r"\.\d{3,}$")
POSE_PATH_RE = re.compile(r'^pose\.bones\["(.+?)"\]\.(\w+)')
GLTF_OUTPUT_GROUP = "glTF Material Output"

# Required bones of Godot 4.8 SkeletonProfileHumanoid -> nearest required ancestor.
HUMANOID_REQUIRED = {"Hips": None, "Spine": "Hips", "Head": "Spine"}
for _side in ("Left", "Right"):
    HUMANOID_REQUIRED |= {
        f"{_side}Shoulder": "Spine",
        f"{_side}UpperArm": f"{_side}Shoulder",
        f"{_side}LowerArm": f"{_side}UpperArm",
        f"{_side}Hand": f"{_side}LowerArm",
        f"{_side}UpperLeg": "Hips",
        f"{_side}LowerLeg": f"{_side}UpperLeg",
        f"{_side}Foot": f"{_side}LowerLeg",
    }


class Findings(list):
    def error(self, code: str, obj: str | None, detail: str) -> None:
        self.append({"severity": "error", "code": code, "object": obj, "detail": detail})

    def note(self, code: str, obj: str | None, detail: str) -> None:
        self.append({"severity": "note", "code": code, "object": obj, "detail": detail})

    def verdict(self) -> str:
        if any(f["severity"] == "error" for f in self):
            return "NO_SHIP"
        return "SHIP_WITH_NOTES" if self else "SHIP"


# --------------------------------------------------------------------------- shared with render and export


def script_args() -> list[str]:
    return sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []


def sha256_file(path: str | Path) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def write_json(path: str | Path, data: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load_source(path: str | Path) -> None:
    if bpy.app.version < (5, 3, 0):
        raise RuntimeError(f"Blender 5.3 or newer required, this is {bpy.app.version_string}")
    path = Path(path).resolve()
    suffix = path.suffix.lower()
    if suffix == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    elif suffix in (".glb", ".gltf"):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(path), merge_vertices=True)
    else:
        raise ValueError(f"unsupported source {path.name!r}: use .blend, .glb or .gltf")
    # Blender leaves viewport-hidden objects unevaluated, which would skip their modifiers.
    for obj in export_objects():
        obj.hide_viewport = False
        for coll in obj.users_collection:
            coll.hide_viewport = False
        if obj.name in bpy.context.view_layer.objects:
            obj.hide_set(False)
    bpy.context.view_layer.update()


def export_objects() -> list[bpy.types.Object]:
    """Objects the exporter will write: everything render-enabled except cameras and lights.

    Boolean cutters and reference geometry opt out with hide_render (object or all its collections).
    """
    return sorted(
        (
            o
            for o in bpy.context.scene.objects
            if o.type not in {"CAMERA", "LIGHT", "LIGHT_PROBE", "SPEAKER"}
            and not o.hide_render
            and not all(c.hide_render for c in o.users_collection)
        ),
        key=lambda o: o.name,
    )


# --------------------------------------------------------------------------- mesh


def _read(collection: Any, attr: str, width: int = 1, dtype: Any = np.int64) -> np.ndarray:
    out = np.empty(len(collection) * width, dtype=np.float32 if dtype is float else np.int32)
    collection.foreach_get(attr, out)
    return out.reshape(-1, width).astype(dtype) if width > 1 else out.astype(dtype)


def check_mesh(obj: Any, mesh: Any, findings: Findings, weld: bool = False) -> tuple[dict[str, Any], np.ndarray]:
    """Topology of one evaluated mesh. Returns metrics and world-space triangle areas.

    `weld` joins vertices by position first: GLB files split them at every hard edge and UV cut.
    """
    name = obj.name
    mesh.calc_loop_triangles()
    metrics: dict[str, Any] = {"triangles": len(mesh.loop_triangles), "vertices": len(mesh.vertices)}
    if not len(mesh.loop_triangles):
        findings.error("EMPTY_MESH", name, "evaluated mesh has no faces")
        return metrics, np.zeros(0)
    local = _read(mesh.vertices, "co", 3, float)
    if not np.isfinite(local).all():
        findings.error("NON_FINITE", name, "vertex coordinates contain NaN or infinity")
        return metrics, np.zeros(len(mesh.loop_triangles))
    matrix = np.array(obj.matrix_world)
    world = local @ matrix[:3, :3].T + matrix[:3, 3]

    edges = _read(mesh.edges, "vertices", 2)
    loop_vert = _read(mesh.loops, "vertex_index")
    loop_edge = _read(mesh.loops, "edge_index")
    loose = int((np.bincount(edges.ravel(), minlength=len(local)) == 0).sum())
    wire = int((np.bincount(loop_edge, minlength=len(edges)) == 0).sum())
    if loose or wire:
        findings.note("LOOSE_GEOMETRY", name, f"{loose} loose vertices, {wire} edges without a face")
    starts = _read(mesh.polygons, "loop_start")
    totals = _read(mesh.polygons, "loop_total")
    following = np.arange(len(loop_vert)) + 1
    following[starts + totals - 1] = starts
    places, place_of = np.unique(np.round(world, 5), axis=0, return_inverse=True)
    if weld:
        loop_vert = place_of.ravel()[loop_vert]
        pairs = np.sort(np.stack([loop_vert, loop_vert[following]], axis=1), axis=1)
        edges, loop_edge = np.unique(pairs, axis=0, return_inverse=True)
        loop_edge = loop_edge.ravel()
    elif len(places) < len(world):
        findings.note("DUPLICATE_VERTICES", name, f"{len(world) - len(places)} vertices share a position (0.01 mm grid)")

    faces_per_edge = np.bincount(loop_edge, minlength=len(edges))
    boundary = int((faces_per_edge == 1).sum())
    crowded = faces_per_edge > 2
    metrics["boundary_edges"] = boundary
    if crowded.any():
        # Welding also joins separate parts that merely touch, so it cannot prove a fault.
        report = findings.note if weld else findings.error
        report("NON_MANIFOLD", name, f"{int(crowded.sum())} edges have more than two faces")

    # Two faces that agree on orientation walk their shared edge in opposite directions.
    forward = edges[loop_edge, 0] == loop_vert
    manifold = faces_per_edge[loop_edge] == 2
    same = np.bincount(loop_edge[manifold & forward], minlength=len(edges)) == 2
    same |= np.bincount(loop_edge[manifold & ~forward], minlength=len(edges)) == 2
    if same.any():
        findings.error("FLIPPED_FACES", name, f"{int(same.sum())} edges join faces with opposite normals")

    tris = _read(mesh.loop_triangles, "vertices", 3)
    a, b, c = (world[tris[:, i]] for i in range(3))
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    if not (boundary or crowded.any() or same.any()):
        volume = float(np.einsum("ij,ij->i", a - world.mean(0), np.cross(b - world.mean(0), c - world.mean(0))).sum() / 6)
        if volume < 0 and np.linalg.det(matrix[:3, :3]) > 0:
            findings.error("INVERTED_NORMALS", name, "closed mesh is inside out; recalculate normals outside")
    degenerate = int((areas < 1e-12).sum())
    if degenerate:
        findings.note("DEGENERATE_FACES", name, f"{degenerate} zero-area triangles")
    metrics["ngons"] = int((totals > 4).sum())
    return metrics, areas


# --------------------------------------------------------------------------- materials, UVs, texel density


def _trees(tree: Any, seen: set[str]) -> Any:
    if tree and tree.name not in seen:
        seen.add(tree.name)
        yield tree
        for node in tree.nodes:
            if node.type == "GROUP":
                yield from _trees(node.node_tree, seen)


def _images_into(socket: Any, seen: set[Any]) -> list[tuple[Any, str]]:
    """Image nodes upstream of a socket with the colour channel read, e.g. (image, "Green")."""
    found: list[tuple[Any, str]] = []
    for link in socket.links:
        node = link.from_node
        channel = link.from_socket.name
        if node.type == "TEX_IMAGE":
            if node.image:
                found.append((node.image, "Color"))
            continue
        if (node, channel) in seen:
            continue
        seen.add((node, channel))
        if node.type == "GROUP" and node.node_tree:
            for tree in _trees(node.node_tree, set()):
                found += [(n.image, "Color") for n in tree.nodes if n.type == "TEX_IMAGE" and n.image]
        for inp in node.inputs:
            for image, upstream in _images_into(inp, seen):
                split = node.type == "SEPARATE_COLOR" and upstream == "Color"
                found.append((image, channel if split else upstream))
    return found


def check_material(mat: Any, budget: dict[str, Any], findings: Findings) -> dict[str, Any]:
    """Colour spaces, ORM wiring and texture sizes. Returns the texture size used for texel density."""
    info: dict[str, Any] = {"name": mat.name, "textures": [], "texture_px": None}
    nodes = mat.node_tree.nodes if mat.node_tree else []
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        findings.note("NO_PRINCIPLED", mat.name, "no Principled BSDF; glTF exports little or nothing of this material")
        return info
    slots = {k: _images_into(bsdf.inputs[k], set()) for k in ("Base Color", "Metallic", "Roughness", "Normal")}
    outputs = [n for n in nodes if n.type == "GROUP" and n.node_tree and n.node_tree.name == GLTF_OUTPUT_GROUP]
    slots["Occlusion"] = [
        hit for n in outputs if "Occlusion" in n.inputs for hit in _images_into(n.inputs["Occlusion"], set())
    ]
    expected = {"Occlusion": "Red", "Roughness": "Green", "Metallic": "Blue"}
    sizes: dict[str, int] = {}
    for slot, hits in slots.items():
        for image, channel in hits:
            if min(image.size) < 1:
                findings.error("IMAGE_MISSING", mat.name, f"{slot} image {image.name!r} has no pixels on disk")
                continue
            sizes[image.name] = max(image.size)
            if slot == "Base Color":
                info["texture_px"] = math.sqrt(image.size[0] * image.size[1])
                if image.colorspace_settings.is_data:
                    findings.error("BASE_COLOR_NOT_SRGB", mat.name, f"{image.name!r} is Non-Color but feeds Base Color")
            elif not image.colorspace_settings.is_data:
                findings.error("DATA_MAP_NOT_NON_COLOR", mat.name, f"{image.name!r} feeds {slot} and must be Non-Color")
            if slot in expected and channel in ("Red", "Green", "Blue") and channel != expected[slot]:
                findings.note("ORM_CHANNEL", mat.name, f"{slot} reads {channel}; ORM packs it in {expected[slot]}")
    packed = {i.name for i, ch in slots["Roughness"] if ch != "Color"} & {i.name for i, ch in slots["Metallic"] if ch != "Color"}
    if packed and not slots["Occlusion"]:
        findings.note("AO_NOT_EXPORTED", mat.name, f"ORM map has no link into the {GLTF_OUTPUT_GROUP!r} Occlusion socket")
    for image_name, px in sorted(sizes.items()):
        info["textures"].append({"image": image_name, "px": px})
        limits = budget["texture_px"]
        if px > limits["max"]:
            findings.error("TEXTURE_OVER_MAX", mat.name, f"{image_name!r} is {px} px, max {limits['max']}")
        elif px > limits["target"]:
            findings.note("TEXTURE_OVER_TARGET", mat.name, f"{image_name!r} is {px} px, target {limits['target']}")
    return info


def check_uvs(name: str, mesh: Any, areas: np.ndarray, materials: list[dict[str, Any] | None], findings: Findings) -> list[dict[str, Any]]:
    """Texel density per textured slot: texture_px * sqrt(uv_area / world_area)."""
    textured = [i for i, m in enumerate(materials) if m and m["textures"]]
    slot_of = _read(mesh.loop_triangles, "material_index")
    textured = [i for i in textured if (slot_of == i).any()]
    if not textured:
        return []
    layer = mesh.uv_layers.active
    if layer is None:
        findings.error("UV_MISSING", name, "textured material on a mesh without UVs")
        return []
    uv = _read(layer.uv, "vector", 2, float)[_read(mesh.loop_triangles, "loops", 3)]
    ab, ac = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    uv_areas = np.abs(ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]) / 2
    out = []
    for i in textured:
        mask = slot_of == i
        world_area, uv_area = float(areas[mask].sum()), float(uv_areas[mask].sum())
        if uv_area < 1e-9 or world_area < 1e-12:
            findings.error("UV_ZERO_AREA", name, f"slot {i} ({materials[i]['name']}) has no UV area")
            continue
        flat = int((uv_areas[mask] < 1e-12).sum())
        if flat:
            findings.note("UV_ZERO_AREA_FACES", name, f"{flat} textured triangles have no UV area")
        if materials[i]["texture_px"]:
            density = materials[i]["texture_px"] * math.sqrt(uv_area / world_area)
            out.append({"material": materials[i]["name"], "px_per_m": round(density, 1)})
    return out


# --------------------------------------------------------------------------- names, rigs, actions


def check_name(obj: Any, findings: Findings, declared: set[str]) -> str | None:
    suffix = godot_suffix(obj.name)
    custom = str(obj.get("godot_suffix", "")).lstrip("-_$").lower() or None
    if suffix and custom != suffix and obj.name not in declared:
        findings.error(
            "GODOT_SUFFIX",
            obj.name,
            f"Godot treats this name as '-{suffix}'. Rename it, or declare it with the custom property godot_suffix={suffix!r}",
        )
    elif custom and custom != suffix:
        findings.error("GODOT_SUFFIX_LOST", obj.name, f"declares godot_suffix={custom!r} but the name does not end in '-{custom}'")
    if obj.type == "MESH":
        hidden = godot_suffix(obj.data.name)
        if hidden in MESH_NAME_SUFFIXES and hidden != suffix:
            findings.error("GODOT_SUFFIX_MESH", obj.name, f"mesh data name {obj.data.name!r} makes Godot add '-{hidden}'; rename the data")
    if NUMBERED_RE.search(obj.name):
        findings.note("NUMBERED_NAME", obj.name, "Blender duplicate name; Godot turns the dot into an underscore")
    return suffix


def check_skin(obj: Any, mesh: Any, armature: Any, limit: int, findings: Findings) -> int:
    """Highest number of deform bones on one vertex."""
    deform = {b.name for b in armature.data.bones if b.use_deform}
    groups = {g.index for g in obj.vertex_groups if g.name in deform}
    counts = [sum(1 for g in v.groups if g.group in groups and g.weight > 1e-6) for v in mesh.vertices]
    over = sum(1 for n in counts if n > limit)
    bare = counts.count(0)
    if over:
        findings.error("BONE_WEIGHTS", obj.name, f"{over} vertices have more than {limit} bone weights (worst {max(counts)}); limit totals to {limit}")
    if bare:
        findings.error("UNWEIGHTED", obj.name, f"{bare} vertices have no bone weight")
    return max(counts, default=0)


def check_armature(obj: Any, humanoid: bool, findings: Findings) -> dict[str, Any]:
    bones = obj.data.bones
    roots = [b.name for b in bones if b.parent is None]
    if len(roots) != 1:
        findings.error("RIG_ROOTS", obj.name, f"needs exactly one root bone, found {len(roots)}: {roots[:6]}")
    if humanoid:
        missing = [b for b in HUMANOID_REQUIRED if b not in bones]
        if missing:
            findings.error("NOT_HUMANOID", obj.name, f"SkeletonProfileHumanoid bones missing: {missing}")
        for name, ancestor in HUMANOID_REQUIRED.items():
            if ancestor and name in bones and ancestor in bones:
                if ancestor not in {p.name for p in bones[name].parent_recursive}:
                    findings.error("HUMANOID_HIERARCHY", obj.name, f"{name} must descend from {ancestor}")
    return {"name": obj.name, "type": "ARMATURE", "bones": len(bones), "roots": roots}


def check_actions(bones: set[str], findings: Findings) -> list[dict[str, Any]]:
    """Blender 5.3 layered actions: fcurves live in a strip's channelbag for a slot."""
    out = []
    for action in sorted(bpy.data.actions, key=lambda a: a.name):
        curves = []
        for layer in action.layers:
            for strip in layer.strips:
                for slot in action.slots:
                    bag = strip.channelbag(slot)
                    if bag:
                        curves += list(bag.fcurves)
        if not curves:
            findings.note("EMPTY_ACTION", action.name, "action has no keyed channels")
        hits = [(m, c) for c in curves if (m := POSE_PATH_RE.match(c.data_path))]
        orphans = sorted({m.group(1) for m, _ in hits} - bones)
        if orphans:
            findings.note("ACTION_BONES", action.name, f"keys bones that are not in any rig: {orphans[:6]}")
        if any(m.group(2) == "scale" and any(abs(k.co[1] - 1) > 1e-3 for k in c.keyframe_points) for m, c in hits):
            findings.note("SCALE_KEYS", action.name, "keys bone scale; confirm it survives retargeting in Godot")
        start, end = action.frame_range
        out.append({"name": action.name, "frames": [round(start, 2), round(end, 2)], "channels": len(curves)})
    return out


# --------------------------------------------------------------------------- whole scene


def _over_budget(code: str, label: str, value: int, limits: dict[str, int], findings: Findings, obj: str | None = None) -> None:
    if value > limits["max"]:
        findings.error(f"{code}_OVER_MAX", obj, f"{value} {label}, max {limits['max']}")
    elif value > limits["target"]:
        findings.note(f"{code}_OVER_TARGET", obj, f"{value} {label}, target {limits['target']}")


def _check_lods(rows: list[dict[str, Any]], ratios: list[float], findings: Findings) -> None:
    chains: dict[str, dict[int, dict[str, Any]]] = {}
    for row in rows:
        m = LOD_RE.match(row["name"])
        if m:
            row["lod"] = int(m.group(2))
            chains.setdefault(m.group(1), {})[row["lod"]] = row
    for base, chain in chains.items():
        if 0 not in chain:
            findings.error("LOD_NO_BASE", base, f"has LODs {sorted(chain)} but no _LOD0")
            continue
        full = max(1, chain[0]["triangles"])
        for level in sorted(chain)[1:]:
            ratio = chain[level]["triangles"] / full
            budget = ratios[min(level, len(ratios) - 1)]
            if ratio >= 1:
                findings.error("LOD_NOT_REDUCED", chain[level]["name"], f"{ratio:.0%} of LOD0 triangles")
            elif ratio > budget * 1.1:
                findings.note("LOD_OVER_RATIO", chain[level]["name"], f"{ratio:.0%} of LOD0, budget {budget:.0%}")


def validate_scene(
    source: str | Path, profile: str, declared: set[str] = frozenset(), humanoid: bool = True
) -> dict[str, Any]:
    """Validate the loaded scene. `source` is only hashed and named."""
    budgets = json.loads((HERE / "budgets.json").read_text(encoding="utf-8"))
    budget = budgets["profiles"][profile]
    findings = Findings()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    rows: list[dict[str, Any]] = []
    materials: dict[str, dict[str, Any]] = {}
    densities: list[tuple[str, float]] = []
    bones: set[str] = set()
    armatures = 0

    for obj in export_objects():
        if obj.name not in bpy.context.view_layer.objects:
            findings.error("NOT_IN_VIEW_LAYER", obj.name, "in an excluded collection; include it or disable it for render")
            continue
        suffix = check_name(obj, findings, set(declared))
        for label, scale in (("object", obj.scale), ("world", obj.matrix_world.to_scale())):
            if any(abs(s - 1) > 1e-4 for s in scale):
                findings.error("UNAPPLIED_SCALE", obj.name, f"{label} scale {tuple(round(s, 4) for s in scale)}, need (1, 1, 1)")
                break
        if obj.type == "ARMATURE":
            armatures += 1
            bones |= {b.name for b in obj.data.bones}
            rows.append(check_armature(obj, humanoid and profile == "character", findings))
            continue
        if obj.type == "EMPTY":
            if obj.instance_type == "COLLECTION":
                findings.error("UNREALIZED_INSTANCES", obj.name, "collection instance is not measured; make instances real")
            continue
        if obj.type != "MESH":
            findings.error("NOT_A_MESH", obj.name, f"{obj.type} object; convert to mesh so the export matches this report")
            continue

        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
        metrics, areas = check_mesh(obj, mesh, findings, weld=Path(source).suffix.lower() != ".blend")
        row = {"name": obj.name, "type": "MESH", "suffix": suffix, **metrics}
        rows.append(row)
        skin = [m for m in obj.modifiers if m.type == "ARMATURE" and m.object]
        others = [m.name for m in obj.modifiers if m.type != "ARMATURE" and m.show_viewport]
        if obj.data.shape_keys and others:
            findings.error("SHAPE_KEY_MODIFIERS", obj.name, f"glTF drops modifiers on shape-key meshes; apply {others} first")
        if skin and metrics["triangles"]:
            row["max_influences"] = check_skin(obj, mesh, skin[0].object, budgets["max_bone_influences"], findings)
            if metrics["ngons"]:
                findings.note("NGONS_DEFORMING", obj.name, f"{metrics['ngons']} n-gons on a skinned mesh")

        if suffix not in ENGINE_ONLY_SUFFIXES and metrics["triangles"]:
            slots = [s.material for s in obj.material_slots]
            row["material_slots"] = len(slots)
            _over_budget("MATERIAL_SLOTS", "material slots", len(slots), budget["material_slots"], findings, obj.name)
            used = set(_read(mesh.polygons, "material_index").tolist())
            if None in slots or not slots:
                findings.note("NO_MATERIAL", obj.name, "has faces or slots without a material")
            unused = [i for i in range(len(slots)) if i not in used]
            if unused:
                findings.note("UNUSED_SLOTS", obj.name, f"material slots {unused} have no faces")
            for mat in slots:
                if mat and mat.name not in materials:
                    materials[mat.name] = check_material(mat, budget, findings)
            infos = [materials[m.name] if m else None for m in slots]
            row["texel_density"] = check_uvs(obj.name, mesh, areas, infos, findings)
            densities += [(obj.name, d["px_per_m"]) for d in row["texel_density"]]
        evaluated.to_mesh_clear()

    instanced = sorted({i.parent.name for i in depsgraph.object_instances if i.is_instance and i.parent and not i.parent.hide_render})
    for name in instanced:
        if not any(f["code"] == "UNREALIZED_INSTANCES" and f["object"] == name for f in findings):
            findings.error("UNREALIZED_INSTANCES", name, "generates instances that are not measured; realize them")

    meshes = [r for r in rows if r["type"] == "MESH"]
    visible = [r for r in meshes if r["suffix"] not in ENGINE_ONLY_SUFFIXES]
    if not visible:
        findings.error("NO_MESHES", None, "nothing visible to export")
    if profile == "character" and not armatures:
        findings.error("NO_RIG", None, "character profile without an armature; use another profile for a static figure")
    _check_lods(visible, budget["lod_ratios"], findings)
    main = [r for r in visible if not r.get("lod")]
    triangles = sum(r["triangles"] for r in main)
    _over_budget("TRIANGLES", "triangles", triangles, budget["triangles"], findings)
    actions = check_actions(bones, findings)
    limits = budget["texel_px_per_m"]
    for name, density in densities:
        if not limits["min"] <= density <= limits["max"]:
            findings.note("TEXEL_DENSITY", name, f"{density} px/m, budget {limits['min']}-{limits['max']}")
    if densities and max(d for _, d in densities) > 2 * min(d for _, d in densities):
        findings.note("TEXEL_UNEVEN", None, "texel density varies by more than 2x across the asset")
    if abs(bpy.context.scene.unit_settings.scale_length - 1) > 1e-6:
        findings.note("UNIT_SCALE", None, "scene unit scale is not 1; glTF ignores it and exports 1 unit = 1 m")

    return {
        "schema": SCHEMA,
        "blender": bpy.app.version_string,
        "source": Path(source).name,
        "source_sha256": sha256_file(source),
        "profile": profile,
        "verdict": findings.verdict(),
        "totals": {
            "objects": len(rows),
            "triangles": triangles,
            "lod_triangles": sum(r["triangles"] for r in visible if r.get("lod")),
            "engine_only_triangles": sum(r["triangles"] for r in meshes if r not in visible),
            "materials": len(materials),
            "textures": len({t["image"] for m in materials.values() for t in m["textures"]}),
            "armatures": armatures,
            "actions": actions,
        },
        "objects": rows,
        "materials": sorted(materials.values(), key=lambda m: m["name"]),
        "findings": list(findings),
    }


def add_validation_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--profile", required=True, choices=("prop", "character", "env", "vehicle"))
    parser.add_argument("--declare", action="append", default=[], metavar="OBJECT", help="object whose Godot suffix is intended")
    parser.add_argument("--non-humanoid", action="store_true", help="skip SkeletonProfileHumanoid for creature rigs")


def main() -> int:
    parser = argparse.ArgumentParser(prog="blender_validate.py")
    parser.add_argument("source")
    parser.add_argument("--report", required=True)
    add_validation_args(parser)
    args = parser.parse_args(script_args())
    load_source(args.source)
    report = validate_scene(args.source, args.profile, set(args.declare), not args.non_humanoid)
    write_json(args.report, report)
    return EXIT_CODES[report["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
