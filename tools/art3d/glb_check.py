"""GLB container checks and Godot name-suffix rules. Stdlib only: no bpy, so it runs anywhere."""

from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any

GLB_MAGIC = 0x46546C67  # "glTF"
JSON_CHUNK = 0x4E4F534A  # "JSON"
DRACO = "KHR_draco_mesh_compression"

# Longest first, so "convcolonly" is never read as "col".
GODOT_SUFFIXES = (
    "convcolonly", "colonly", "convcol", "navmesh", "occonly", "vehicle", "rigid", "noimp", "wheel", "col", "occ",
)
# Suffixes whose mesh is never drawn by Godot; everything else keeps a visible mesh.
ENGINE_ONLY_SUFFIXES = frozenset({"convcolonly", "colonly", "navmesh", "occonly", "noimp"})
# Godot also applies these three when they end the *mesh datablock* name.
MESH_NAME_SUFFIXES = frozenset({"col", "convcol", "occ"})

_ALTS = "|".join(GODOT_SUFFIXES)
# Godot 4.8 ignores case and trailing digits, dots, underscores and spaces, so "Tyre_Wheel.001" is a wheel.
_END_RE = re.compile(rf"[-_$]({_ALTS})[\d\s._]*$", re.IGNORECASE)
# "$suffix" matches anywhere in the name.
_DOLLAR_RE = re.compile(rf"\$({_ALTS})", re.IGNORECASE)


class GlbError(ValueError):
    """The file is not a GLB this pipeline may hand over."""


def godot_suffix(name: str) -> str | None:
    """The import suffix Godot 4.8 would act on for this node name, or None."""
    m = _END_RE.search(name) or _DOLLAR_RE.search(name)
    return m.group(1).lower() if m else None


def strip_godot_suffix(name: str) -> str:
    return _DOLLAR_RE.sub("", _END_RE.sub("", name)) or "Mesh"


def _triangles(doc: dict[str, Any], mesh_index: int) -> int:
    total = 0
    for prim in doc["meshes"][mesh_index].get("primitives", []):
        accessor = prim.get("indices", prim.get("attributes", {}).get("POSITION"))
        count = doc["accessors"][accessor]["count"] if accessor is not None else 0
        mode = prim.get("mode", 4)
        if mode == 4:
            total += count // 3
        elif mode in (5, 6):
            total += max(0, count - 2)
    return total


def inspect_glb(path: str | Path, target: str = "godot") -> dict[str, Any]:
    """Reparse a GLB header and JSON chunk; raise GlbError on anything the target cannot take."""
    path = Path(path)
    data = path.read_bytes()
    if len(data) < 20:
        raise GlbError(f"{path.name}: {len(data)} bytes is too short for a GLB")
    magic, version, length, chunk_len, chunk_type = struct.unpack_from("<5I", data)
    if magic != GLB_MAGIC:
        raise GlbError(f"{path.name}: bad magic 0x{magic:08x}")
    if version != 2:
        raise GlbError(f"{path.name}: glTF version {version}, need 2")
    if length != len(data):
        raise GlbError(f"{path.name}: header length {length} != file size {len(data)}")
    if chunk_type != JSON_CHUNK or 20 + chunk_len > len(data):
        raise GlbError(f"{path.name}: first chunk is not a complete JSON chunk")
    try:
        doc = json.loads(data[20 : 20 + chunk_len])
    except ValueError as exc:
        raise GlbError(f"{path.name}: JSON chunk does not parse ({exc})") from exc

    required = sorted(doc.get("extensionsRequired", []))
    used = sorted(doc.get("extensionsUsed", []))
    if target == "godot" and DRACO in {*required, *used}:
        raise GlbError(f"{path.name}: uses {DRACO}, which Godot 4.8 cannot import; export with Draco off")
    nodes = []
    for index, node in enumerate(doc.get("nodes", [])):
        tris = _triangles(doc, node["mesh"]) if "mesh" in node else None
        nodes.append({"name": node.get("name", f"node_{index}"), "triangles": tris})
    if target == "web":
        left = [n["name"] for n in nodes if godot_suffix(n["name"])]
        if left:
            raise GlbError(f"{path.name}: Godot-only node names left in a web export: {left}")
    return {
        "version": version,
        "length": length,
        "extensions_required": required,
        "extensions_used": used,
        "nodes": nodes,
        "triangles": sum(n["triangles"] or 0 for n in nodes),
        "animations": [a.get("name", "") for a in doc.get("animations", [])],
    }


def godot_import_check(glb: str | Path, godot: str = "godot", timeout: float = 180) -> dict[str, Any]:
    """Import one GLB in a throwaway Godot project. `--import` exits 0 on failure, so read the .import files."""
    glb = Path(glb)
    with tempfile.TemporaryDirectory(prefix="art3d_godot_") as tmp:
        project = Path(tmp) / "project"
        project.mkdir()
        (project / "project.godot").write_text('config_version=5\n[application]\nconfig/name="import_check"\n', encoding="utf-8")
        (project / glb.name).write_bytes(glb.read_bytes())
        env = dict(os.environ)
        for key in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            env[key] = str(Path(tmp) / key.lower())
        proc = subprocess.run(
            [godot, "--headless", "--path", str(project), "--import"],
            capture_output=True, text=True, errors="replace", timeout=timeout, env=env, check=False,
        )
        sidecars = sorted(project.rglob("*.import"))
        invalid = [p.name for p in sidecars if "valid=false" in p.read_text(encoding="utf-8")]
        scene = project / f"{glb.name}.import"
        imported = scene.is_file() and any((project / ".godot" / "imported").glob(f"{glb.name}-*.scn"))
        return {
            "ok": proc.returncode == 0 and imported and not invalid,
            "exit_code": proc.returncode,
            "invalid": invalid,
            "imported": imported,
            "errors": [line for line in (proc.stdout + proc.stderr).splitlines() if line.startswith("ERROR")][:10],
        }
