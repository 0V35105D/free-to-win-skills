"""Validate, then export a GLB for Godot 4.8 or the web from headless Blender 5.3.

Run it through run_art3d.py. The source file is only read: every change happens in memory,
the scene is never saved, and the source hash is compared again after the export.
A refused or rejected export leaves no GLB behind.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.dont_write_bytecode = True

from blender_validate import (  # noqa: E402
    EXIT_CODES,
    add_validation_args,
    export_objects,
    load_source,
    script_args,
    sha256_file,
    validate_scene,
    write_json,
)
from glb_check import (  # noqa: E402
    ENGINE_ONLY_SUFFIXES,
    GlbError,
    godot_import_check,
    godot_suffix,
    inspect_glb,
    strip_godot_suffix,
)

SCHEMA = "ftw.art3d.export.v1"


def strip_for_web() -> list[str]:
    """Drop collision, occluder and navigation proxies; unsuffix the meshes Godot would still draw."""
    dropped = []
    for obj in export_objects():
        suffix = godot_suffix(obj.name)
        if suffix in ENGINE_ONLY_SUFFIXES:
            for child in obj.children:
                world = child.matrix_world.copy()
                child.parent = obj.parent
                child.matrix_world = world
            dropped.append(obj.name)
            bpy.data.objects.remove(obj)
        elif suffix:
            obj.name = strip_godot_suffix(obj.name)
    bpy.context.view_layer.update()
    return dropped


def prepare_shape_keys() -> bool:
    """Return whether export_apply is safe. It destroys shape keys, so with any present the other
    meshes get their modifiers baked here instead (Armature stays live for skinning)."""
    meshes = [o for o in export_objects() if o.type == "MESH"]
    if not any(o.data.shape_keys for o in meshes):
        return True
    for obj in meshes:
        names = [m.name for m in obj.modifiers if m.type != "ARMATURE" and m.show_viewport]
        if obj.data.shape_keys or not names:
            continue
        obj.data = obj.data.copy()
        with bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj]):
            for name in names:
                bpy.ops.object.modifier_apply(modifier=name)
    return False


def export_glb(path: Path, apply: bool) -> None:
    bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        export_yup=True,
        export_apply=apply,
        export_animation_mode="ACTIONS",
        export_draco_mesh_compression_enable=False,  # Godot 4.8 cannot import Draco
        export_meshopt_compression_enable=False,
        export_all_influences=False,
        export_cameras=False,
        export_lights=False,
        export_extras=False,
        use_renderable=True,
        use_active_scene=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="blender_export_godot.py")
    parser.add_argument("source")
    parser.add_argument("--out", required=True, type=Path, help="GLB to write")
    parser.add_argument("--report", required=True)
    parser.add_argument("--target", choices=("godot", "web"), default="godot")
    parser.add_argument("--godot", metavar="BIN", help="also import the GLB with this Godot binary")
    add_validation_args(parser)
    args = parser.parse_args(script_args())
    source, out = Path(args.source).resolve(), args.out.resolve()
    if out == source:
        raise ValueError("--out would overwrite the source")
    if out.suffix.lower() != ".glb":
        raise ValueError("--out must end in .glb")
    out.unlink(missing_ok=True)

    load_source(source)
    validation = validate_scene(source, args.profile, set(args.declare), not args.non_humanoid)
    report: dict[str, Any] = {
        "schema": SCHEMA,
        "blender": bpy.app.version_string,
        "source": source.name,
        "source_sha256": validation["source_sha256"],
        "target": args.target,
        "verdict": validation["verdict"],
        "validation": validation,
        "stripped": [],
        "glb": None,
        "godot": None,
        "errors": [],
        "notes": [],
    }
    if validation["verdict"] == "NO_SHIP":
        report["errors"].append("validation refused the source; nothing exported")
        write_json(args.report, report)
        return EXIT_CODES["NO_SHIP"]

    if args.target == "web":
        report["stripped"] = strip_for_web()
    apply = prepare_shape_keys()
    totals = validation["totals"]
    expected = totals["triangles"] + totals["lod_triangles"]
    expected += totals["engine_only_triangles"] if args.target == "godot" else 0
    with tempfile.TemporaryDirectory(prefix="art3d_export_") as tmp:
        built = Path(tmp) / out.name
        export_glb(built, apply)
        try:
            report["glb"] = inspect_glb(built, args.target)
            if report["glb"]["triangles"] != expected:
                raise GlbError(f"GLB has {report['glb']['triangles']} triangles, validation counted {expected}")
            if args.godot and args.target == "godot":
                report["godot"] = godot_import_check(built, args.godot)
                if not report["godot"]["ok"]:
                    raise GlbError("Godot did not import the GLB cleanly")
        except GlbError as exc:
            report["errors"].append(str(exc))
            report["verdict"] = "NO_SHIP"
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(built, out)
            lost = sorted({a["name"] for a in totals["actions"] if a["channels"]} - set(report["glb"]["animations"]))
            if lost:
                report["notes"].append(f"actions not in the GLB: {lost}; push object actions onto NLA tracks")
                report["verdict"] = "SHIP_WITH_NOTES"
            report["glb"]["sha256"] = sha256_file(out)
    if sha256_file(source) != validation["source_sha256"]:
        raise RuntimeError("source file changed during export")
    write_json(args.report, report)
    return EXIT_CODES[report["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
