"""Multi-target PBR exporter (Godot 4.8 format=3 .tres, Three.js Web, Blender surfacing) (stdlib core)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import Any

from .catalog import MATERIAL_OUTPUT_TYPES, Catalog, parse_lenient_json
from .graph import find_material_node
from .mm_backend import BackendError, run_export
from .validator import validate_ptex

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_BIT_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
PNG_SAMPLES = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
# (x start, y start, x step, y step) of each Adam7 pass.
ADAM7_PASSES = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
MAX_PNG_RAW_BYTES = 512 * 1024 * 1024
PNG_FEED_BYTES = 64 * 1024
CANONICAL_CHANNELS = ("albedo", "orm", "normal", "height", "emission", "sss")
BLENDER_MAPS = {
    "albedo": ("BC", "sRGB"),
    "orm": ("ORM", "Non-Color"),
    "normal": ("N", "Non-Color"),
    "emission": ("E", "sRGB"),
    "height": ("H", "Non-Color"),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _png_passes(header: tuple[int, ...]) -> list[tuple[int, int, int]]:
    """Return (start, end, stride) offsets of each non-empty pass in the raw scanline stream."""
    width, height, bit_depth, color_type, _, _, interlace = header
    passes: list[tuple[int, int, int]] = []
    start = 0
    for x0, y0, dx, dy in ADAM7_PASSES if interlace else ((0, 0, 1, 1),):
        columns, rows = (width - x0 + dx - 1) // dx, (height - y0 + dy - 1) // dy
        if columns and rows:
            stride = 1 + (columns * bit_depth * PNG_SAMPLES[color_type] + 7) // 8
            passes.append((start, start + stride * rows, stride))
            start += stride * rows
    return passes


def validate_png_file(path: Path) -> tuple[int, int]:
    """Validate PNG framing, checksums, header fields and the complete scanline stream."""
    data = memoryview(path.read_bytes())
    if data[:8] != PNG_SIG:
        raise ValueError(f"{path.name}: invalid PNG signature")
    offset = len(PNG_SIG)
    header: tuple[int, ...] | None = None
    passes: list[tuple[int, int, int]] = []
    decomp = zlib.decompressobj()
    expected = produced = idat_bytes = 0
    seen_plte = seen_idat = idat_closed = False
    while offset < len(data):
        if len(data) - offset < 12:
            raise ValueError(f"{path.name}: truncated PNG chunk")
        length, kind = struct.unpack_from(">I4s", data, offset)
        body, end = offset + 8, offset + 8 + length
        if length > 0x7fffffff or end + 4 > len(data):
            raise ValueError(f"{path.name}: invalid {kind!r} chunk length")
        (crc,) = struct.unpack_from(">I", data, end)
        if zlib.crc32(data[offset + 4:end]) != crc:
            raise ValueError(f"{path.name}: CRC mismatch in {kind!r}")
        if seen_idat and kind != b"IDAT":
            idat_closed = True

        if header is None:
            if kind != b"IHDR" or length != 13:
                raise ValueError(f"{path.name}: expected 13-byte IHDR first")
            header = struct.unpack_from(">IIBBBBB", data, body)
            width, height, bit_depth, color_type, compression, filter_method, interlace = header
            if not all(0 < n <= 0x7fffffff for n in (width, height)):
                raise ValueError(f"{path.name}: invalid PNG dimensions {(width, height)}")
            if bit_depth not in PNG_BIT_DEPTHS.get(color_type, ()):
                raise ValueError(f"{path.name}: illegal IHDR color type {color_type} with bit depth {bit_depth}")
            if compression or filter_method or interlace not in (0, 1):
                raise ValueError(f"{path.name}: illegal IHDR compression, filter or interlace method")
            passes = _png_passes(header)
            expected = passes[-1][1]
            if expected > MAX_PNG_RAW_BYTES:
                raise ValueError(f"{path.name}: {expected} raw image bytes exceed the {MAX_PNG_RAW_BYTES} byte limit")
        elif kind == b"IHDR":
            raise ValueError(f"{path.name}: duplicate IHDR")
        elif kind == b"PLTE":
            if color_type in (0, 4):
                raise ValueError(f"{path.name}: PLTE is forbidden for color type {color_type}")
            if seen_plte or seen_idat:
                raise ValueError(f"{path.name}: duplicate PLTE or PLTE after IDAT")
            limit = 3 * (1 << bit_depth) if color_type == 3 else 768
            if not 3 <= length <= limit or length % 3:
                raise ValueError(f"{path.name}: invalid PLTE length {length}")
            seen_plte = True
        elif kind == b"IDAT":
            if idat_closed:
                raise ValueError(f"{path.name}: non-consecutive IDAT chunks")
            if color_type == 3 and not seen_plte:
                raise ValueError(f"{path.name}: missing PLTE before IDAT")
            seen_idat = True
            idat_bytes += length
            # Small feeds bound each output buffer; max_length bounds the total.
            for pos in range(body, end, PNG_FEED_BYTES):
                if decomp.eof:
                    raise ValueError(f"{path.name}: trailing bytes after the IDAT zlib stream")
                remaining = expected - produced
                try:
                    raw = decomp.decompress(data[pos:min(pos + PNG_FEED_BYTES, end)], remaining + 1)
                except zlib.error as exc:
                    raise ValueError(f"{path.name}: invalid IDAT zlib stream: {exc}") from exc
                if len(raw) > remaining:
                    raise ValueError(f"{path.name}: IDAT holds more than the expected {expected} raw bytes")
                for start, stop, stride in passes:
                    if stop <= produced:
                        continue
                    # First scanline of this pass that starts inside this block.
                    first = max(start, start - (start - produced) // stride * stride)
                    if max(raw[first - produced:stop - produced:stride], default=0) > 4:
                        raise ValueError(f"{path.name}: invalid scanline filter byte")
                produced += len(raw)
        elif kind == b"IEND":
            if not idat_bytes:
                raise ValueError(f"{path.name}: missing IDAT data")
            if produced != expected:
                raise ValueError(f"{path.name}: expected {expected} raw image bytes, got {produced}")
            if not decomp.eof or decomp.unused_data or decomp.unconsumed_tail:
                raise ValueError(f"{path.name}: incomplete IDAT zlib stream or trailing bytes after it")
            if length or end + 4 != len(data):
                raise ValueError(f"{path.name}: invalid IEND or trailing bytes")
            return width, height
        offset = end + 4
    raise ValueError(f"{path.name}: missing IEND")


def inspect_png_header(path: Path) -> tuple[int, int]:
    return validate_png_file(path)


def _camel_name(slug: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", slug) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or "Material"


def _color_rgba_list(val: Any) -> list[float]:
    if isinstance(val, dict):
        return [
            round(float(val.get("r", 1.0)), 6),
            round(float(val.get("g", 1.0)), 6),
            round(float(val.get("b", 1.0)), 6),
            round(float(val.get("a", 1.0)), 6),
        ]
    return [1.0, 1.0, 1.0, 1.0]


def _material_scalars(doc: dict[str, Any]) -> dict[str, Any]:
    mat = find_material_node(doc)
    params = mat.get("parameters", {}) if mat and isinstance(mat.get("parameters"), dict) else {}
    conns = doc.get("connections", [])
    mname = mat.get("name") if mat else None
    wired_ports = {c.get("to_port") for c in conns if c.get("to") == mname}
    albedo_color = _color_rgba_list(params.get("albedo_color"))
    albedo_wired = 0 in wired_ports
    opacity_wired = 7 in wired_ports
    metallic_wired = 1 in wired_ports
    # Missing keys follow what Material Maker 1.8 exports, not the defaults declared in material.mmg.
    # The metallic scalar multiplies a wired texture, so it must not default to zero there.
    return {
        "albedo_color": albedo_color,
        "metallic": round(float(params.get("metallic", 1.0 if metallic_wired else 0.0)), 6),
        "roughness": round(float(params.get("roughness", 1.0)), 6),
        "normal_scale": round(float(params.get("normal", 1.0)), 6),
        "ao_strength": round(float(params.get("ao", 1.0)), 6),
        "depth_scale": round(float(params.get("depth_scale", 0.5)), 6),
        "emission_energy": round(float(params.get("emission_energy", 1.0)), 6),
        "sss": round(float(params.get("sss", 1.0)), 6),
        # flags_transparent alone is not enough: Material Maker ships opaque materials with it set.
        # Opacity is packed into the albedo PNG, which is only written when albedo_tex is wired.
        "transparent": bool(
            params.get("flags_transparent", False)
            and ((opacity_wired and albedo_wired) or albedo_color[3] < 1.0)
        ),
        "wired": {
            "albedo": albedo_wired,
            "metallic": metallic_wired,
            "roughness": 2 in wired_ports,
            "emission": 3 in wired_ports,
            "normal": 4 in wired_ports,
            "ao": 5 in wired_ports,
            "height": 6 in wired_ports,
            "opacity": opacity_wired,
            "sss": 8 in wired_ports,
        },
    }


def _collect_staged_maps(stage_dir: Path, stem: str) -> dict[str, Path]:
    mapping = {
        "albedo": f"{stem}_albedo.png",
        "orm": f"{stem}_orm.png",
        "normal": f"{stem}_normal.png",
        "height": f"{stem}_heightmap.png",
        "emission": f"{stem}_emission.png",
        "sss": f"{stem}_sss.png",
    }
    found: dict[str, Path] = {}
    for ch, fname in mapping.items():
        fp = stage_dir / fname
        if fp.is_file() and fp.stat().st_size > 0:
            found[ch] = fp
    return found


def _verify_png_maps(
    maps: dict[str, Path], expected_size: int, *, check_pixels: bool
) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    for ch, fp in maps.items():
        try:
            w, h = inspect_png_header(fp)
        except ValueError as exc:
            findings.append({"severity": "error", "code": "INVALID_PNG", "object": fp.name, "detail": str(exc)})
            continue
        if w != expected_size or h != expected_size:
            findings.append(
                {
                    "severity": "error",
                    "code": "WRONG_DIMENSIONS",
                    "object": fp.name,
                    "detail": f"expected {expected_size}x{expected_size}, got {w}x{h}",
                }
            )
            continue
        if check_pixels:
            # QA resizing and WebP conversion already require Pillow.
            from PIL import Image, ImageStat

            try:
                with Image.open(fp) as image:
                    image.load()
                    if ch == "normal" and max(ImageStat.Stat(image.convert("RGB")).stddev) < 0.5:
                        findings.append({
                            "severity": "note",
                            "code": "FLAT_NORMAL_MAP",
                            "object": fp.name,
                            "detail": "normal map is nearly constant despite normal_tex being wired",
                        })
            except (OSError, SyntaxError, ValueError) as exc:
                findings.append({"severity": "error", "code": "CORRUPT_PNG", "object": fp.name, "detail": str(exc)})
    return findings


def _apply_orm_scalars(path: Path, scalars: dict[str, Any]) -> list[dict[str, str]]:
    """Bake scalars once into the staged RGB channels shared by all targets."""
    keys = ("ao_strength", "roughness", "metallic")
    if all(scalars[key] == 1.0 for key in keys):
        return []
    try:
        from PIL import Image
    except ImportError:
        return [{
            "severity": "note",
            "code": "ORM_SCALAR_UNAPPLIED",
            "object": path.name,
            "detail": "Pillow unavailable, ORM multipliers could not be baked into the texture",
        }]

    try:
        with Image.open(path) as image:
            bands = list(image.convert("RGB").split())
        for index, key in enumerate(keys):
            factor = scalars[key]
            if factor == 1.0:
                continue
            # MM 1.8 can already fill an unwired B channel with the metallic
            # scalar (within one quantization step). Don't multiply it twice.
            if key == "metallic" and not scalars["wired"]["metallic"]:
                lo, hi = bands[index].getextrema()
                if lo == hi and abs(lo - 255 * factor) <= 1:
                    bands[index].paste(255, (0, 0, *bands[index].size))
            # AO is a strength, so it fades the map towards white; the others multiply.
            base = 255 * (1.0 - factor) if key == "ao_strength" else 0.0
            lut = [max(0, min(255, round(base + value * factor))) for value in range(256)]
            bands[index] = bands[index].point(lut)
        Image.merge("RGB", bands).save(path)
    except (OSError, SyntaxError, ValueError) as exc:
        return [{"severity": "error", "code": "CORRUPT_PNG", "object": path.name, "detail": str(exc)}]

    # Downstream material parameters must not multiply the baked channels again.
    for key in keys:
        scalars[key] = 1.0
    return []


def _normalize_res_prefix(raw: str | None) -> str | None:
    if raw is None or raw == "":
        return None
    if not raw.startswith("res://"):
        raise ValueError("--res-prefix must start with res://")
    relative = raw.removeprefix("res://")
    if relative:
        for segment in relative.split("/"):
            if segment in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]+", segment):
                raise ValueError(f"unsafe --res-prefix segment: {segment!r}")
    return raw


def _res_path(fname: str, res_prefix: str | None) -> str:
    prefix = _normalize_res_prefix(res_prefix) or ""
    return f"{prefix}{fname}" if prefix in ("", "res://") else f"{prefix}/{fname}"


def _build_godot_tres(name: str, files: dict[str, str], scalars: dict[str, Any], res_prefix: str | None) -> str:
    """Build a valid Godot 4.8 format=3 material .tres (avoids MM's format=2 / Texture bugs)."""
    ext_lines: list[str] = []
    prop_lines: list[str] = []
    res_ids: dict[str, str] = {}
    next_id = 1

    for ch in CANONICAL_CHANNELS:
        if ch not in files:
            continue
        rid = str(next_id)
        next_id += 1
        res_ids[ch] = rid
        ext_lines.append(
            f'[ext_resource type="Texture2D" path="{_res_path(files[ch], res_prefix)}" id="{rid}"]'
        )

    ac = scalars["albedo_color"]
    if scalars["transparent"]:
        prop_lines.append("transparency = 1")
    prop_lines.append(f"albedo_color = Color({ac[0]}, {ac[1]}, {ac[2]}, {ac[3]})")
    if "albedo" in res_ids:
        prop_lines.append(f'albedo_texture = ExtResource("{res_ids["albedo"]}")')
    if "orm" in res_ids:
        prop_lines.append("ao_enabled = true")
        prop_lines.append(f'orm_texture = ExtResource("{res_ids["orm"]}")')
    else:
        prop_lines.append(f"metallic = {scalars['metallic']}")
        prop_lines.append(f"roughness = {scalars['roughness']}")
    if "normal" in res_ids:
        prop_lines.append("normal_enabled = true")
        prop_lines.append(f"normal_scale = {scalars['normal_scale']}")
        prop_lines.append(f'normal_texture = ExtResource("{res_ids["normal"]}")')
    if "emission" in res_ids:
        prop_lines.append("emission_enabled = true")
        prop_lines.append(f"emission_energy_multiplier = {scalars['emission_energy']}")
        prop_lines.append(f'emission_texture = ExtResource("{res_ids["emission"]}")')
    if "height" in res_ids and scalars["depth_scale"] > 0.0:
        prop_lines.append("heightmap_enabled = true")
        # Material Maker's Godot 4 ORM template writes 25.0 * depth_scale.
        prop_lines.append(f"heightmap_scale = {scalars['depth_scale'] * 25.0}")
        prop_lines.append(f'heightmap_texture = ExtResource("{res_ids["height"]}")')
    if "sss" in res_ids:
        prop_lines.append("subsurf_scatter_enabled = true")
        prop_lines.append(f"subsurf_scatter_strength = {scalars['sss']}")
        prop_lines.append(f'subsurf_scatter_texture = ExtResource("{res_ids["sss"]}")')

    # ORMMaterial3D drops scalar metallic/roughness when Godot saves it again.
    material_type = "ORMMaterial3D" if "orm" in res_ids else "StandardMaterial3D"
    load_steps = len(ext_lines) + 1
    lines = [
        f'[gd_resource type="{material_type}" load_steps={load_steps} format=3]',
        "",
        *ext_lines,
        "",
        "[resource]",
        *prop_lines,
        "",
    ]
    return "\n".join(lines)


def _godot_step(exe: str, proj: Path, expected_type: str, *args: str) -> dict[str, Any]:
    proc = subprocess.run(
        [exe, "--headless", "--path", str(proj), *args],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
        check=False,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    ok = proc.returncode == 0 and "ERROR:" not in combined
    if args[0] == "--script":
        ok = ok and f"TRES_CHECK_OK:{expected_type}" in combined
    return {
        "checked": True,
        "ok": ok,
        "returncode": proc.returncode,
        "detail": f"{args[0]} (exit {proc.returncode})\n" + "\n".join(combined.strip().splitlines()[-12:]),
    }


def verify_godot_tres(
    tres_path: Path, godot_bin: str = "godot", res_prefix: str | None = None
) -> dict[str, Any]:
    """Load, save and reload the generated .tres inside a throwaway Godot 4.8 headless project."""
    prefix = _normalize_res_prefix(res_prefix) or "res://"
    try:
        exe = shutil.which(godot_bin)
        if not exe:
            return {"checked": False, "ok": False, "detail": f"godot binary not found: {godot_bin}"}
        first_line = tres_path.read_text(encoding="utf-8", errors="replace").partition("\n")[0]
        declared = re.match(r'\[gd_resource type="(ORMMaterial3D|StandardMaterial3D)"[ \]]', first_line)
        if not declared:
            return {"checked": False, "ok": False, "detail": f"unsupported .tres header: {first_line[:200]!r}"}
        expected_type = declared[1]
        with tempfile.TemporaryDirectory(prefix="mm_godot_check_") as tmp:
            proj = Path(tmp)
            (proj / "project.godot").write_text(
                'config_version=5\n[application]\nconfig/name="tres_check"\n',
                encoding="utf-8",
            )
            dest = proj / prefix.removeprefix("res://")
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copy2(tres_path, dest / tres_path.name)
            for fp in tres_path.parent.iterdir():
                if fp.name.startswith(f"{tres_path.stem}_") and fp.suffix == ".png" and fp.is_file():
                    shutil.copy2(fp, dest / fp.name)
            check_gd = proj / "check_tres.gd"
            check_gd.write_text(
                f"""extends SceneTree
func _initialize() -> void:
\tvar mat := ResourceLoader.load({json.dumps(_res_path(tres_path.name, prefix))}) as BaseMaterial3D
\tif mat == null or mat.get_class() != "{expected_type}":
\t\tfail("failed to load {expected_type}")
\t\treturn
\tif ResourceSaver.save(mat, "res://_roundtrip.tres") != OK:
\t\tfail("failed to save {expected_type}")
\t\treturn
\tvar mat2 := ResourceLoader.load("res://_roundtrip.tres", "", ResourceLoader.CACHE_MODE_IGNORE) as BaseMaterial3D
\tif mat2 == null or mat2.get_class() != "{expected_type}":
\t\tfail("failed to reload {expected_type}")
\t\treturn
\tif mat2 is StandardMaterial3D and not (is_equal_approx(mat2.metallic, mat.metallic) and is_equal_approx(mat2.roughness, mat.roughness)):
\t\tfail("metallic/roughness changed after save and reload")
\t\treturn
\tprint("TRES_CHECK_OK:", mat2.get_class())
\tquit(0)

func fail(detail: String) -> void:
\tprinterr("TRES_CHECK_FAIL: ", detail)
\tquit(2)
""",
                encoding="utf-8",
            )
            imported = _godot_step(exe, proj, expected_type, "--import")
            if not imported["ok"]:
                return imported
            return _godot_step(exe, proj, expected_type, "--script", str(check_gd))
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"checked": False, "ok": False, "detail": str(exc)}


def _file_record(dest_root: Path, fp: Path, size: int | None = None) -> dict[str, Any]:
    rec: dict[str, Any] = {
        "path": fp.relative_to(dest_root).as_posix(),
        "bytes": fp.stat().st_size,
        "sha256": _sha256(fp),
    }
    if fp.suffix.lower() == ".png":
        w, h = inspect_png_header(fp)
        rec["width"] = w
        rec["height"] = h
    elif size is not None:
        rec["width"] = size
        rec["height"] = size
    return rec


def _write_web_bundle(
    staged: dict[str, Path],
    dest: Path,
    report_root: Path,
    name: str,
    scalars: dict[str, Any],
    size: int,
    webp: bool,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    dest.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    out_files: dict[str, str] = {}
    for ch in CANONICAL_CHANNELS:
        if ch not in staged or ch == "sss":
            continue
        if webp:
            from PIL import Image

            out_name = f"{name}_{ch}.webp"
            out_fp = dest / out_name
            with Image.open(staged[ch]) as im:
                im.save(out_fp, format="WEBP", lossless=ch in ("normal", "orm"))
        else:
            out_name = f"{name}_{ch}.png"
            out_fp = dest / out_name
            shutil.copy2(staged[ch], out_fp)
        out_files[ch] = out_name
        records.append(_file_record(report_root, out_fp, size=size))

    displacement = "height" in out_files and scalars["depth_scale"] > 0.0
    manifest = {
        "schema_version": 1,
        "format": "threejs_pbr",
        "name": name,
        "size": size,
        "normal_space": "opengl_+y",
        "orm_packing": {"r": "ao", "g": "roughness", "b": "metalness"},
        "color_spaces": {
            "albedo": "sRGB",
            "emission": "sRGB",
            "orm": "NoColor",
            "normal": "NoColor",
            "height": "NoColor",
        },
        "textures": {
            "map": out_files.get("albedo"),
            "normalMap": out_files.get("normal"),
            "aoMap": out_files.get("orm"),
            "roughnessMap": out_files.get("orm"),
            "metalnessMap": out_files.get("orm"),
            "emissiveMap": out_files.get("emission"),
            "displacementMap": out_files["height"] if displacement else None,
        },
        "material": {
            "type": "MeshStandardMaterial",
            "color": scalars["albedo_color"][:3],
            "roughness": scalars["roughness"],
            "metalness": scalars["metallic"],
            "normalScale": [scalars["normal_scale"], scalars["normal_scale"]],
            "aoMapIntensity": scalars["ao_strength"],
            "emissive": [1.0, 1.0, 1.0] if "emission" in out_files else [0.0, 0.0, 0.0],
            "emissiveIntensity": scalars["emission_energy"],
            "displacementScale": scalars["depth_scale"] if displacement else 0.0,
            "transparent": scalars["transparent"],
            "opacity": scalars["albedo_color"][3] if scalars["transparent"] else 1.0,
            "wrapS": "RepeatWrapping",
            "wrapT": "RepeatWrapping",
        },
        "sha256": {
            fname: _sha256(dest / fname)
            for fname in sorted(out_files.values())
        },
    }
    mpath = dest / f"{name}.material.json"
    mpath.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    records.append(_file_record(report_root, mpath))
    return records, out_files


def _write_godot_bundle(
    staged: dict[str, Path],
    dest: Path,
    report_root: Path,
    name: str,
    scalars: dict[str, Any],
    res_prefix: str | None,
) -> tuple[list[dict[str, Any]], Path]:
    dest.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    out_files: dict[str, str] = {}
    for ch in CANONICAL_CHANNELS:
        if ch not in staged:
            continue
        out_name = f"{name}_{ch}.png"
        out_fp = dest / out_name
        shutil.copy2(staged[ch], out_fp)
        out_files[ch] = out_name
        records.append(_file_record(report_root, out_fp))
    tres_fp = dest / f"{name}.tres"
    tres_fp.write_text(_build_godot_tres(name, out_files, scalars, res_prefix), encoding="utf-8")
    records.append(_file_record(report_root, tres_fp))
    return records, tres_fp


def _write_blender_bundle(
    staged: dict[str, Path],
    dest: Path,
    report_root: Path,
    name: str,
    scalars: dict[str, Any],
) -> list[dict[str, Any]]:
    dest.mkdir(parents=True, exist_ok=True)
    asset = _camel_name(name)
    records: list[dict[str, Any]] = []
    textures: dict[str, dict[str, str]] = {}
    for ch, (suffix, colorspace) in BLENDER_MAPS.items():
        if ch not in staged:
            continue
        fname = f"T_{asset}_{suffix}.png"
        out_fp = dest / fname
        shutil.copy2(staged[ch], out_fp)
        textures[ch] = {"file": fname, "colorspace": colorspace}
        records.append(_file_record(report_root, out_fp))
    meta = {
        "schema_version": 1,
        "format": "blender_surfacing_orm",
        "asset": asset,
        "orm_packing": {"r": "Occlusion", "g": "Roughness", "b": "Metallic"},
        "normal_space": "OpenGL_+Y",
        "textures": textures,
        "scalars": {
            "albedo_color": scalars["albedo_color"],
            "ao_strength": scalars["ao_strength"],
            "roughness": scalars["roughness"],
            "metallic": scalars["metallic"],
            "normal_scale": scalars["normal_scale"],
            "emission_energy": scalars["emission_energy"],
            "depth_scale": scalars["depth_scale"],
            "transparent": scalars["transparent"],
        },
    }
    bpath = dest / f"{name}.blender.json"
    bpath.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    records.append(_file_record(report_root, bpath))
    return records


def _planned_artifacts(out_root: Path, name: str, target: str, *, webp: bool, run_qa: bool) -> list[Path]:
    """Every path a bake of this target may write, except the report."""
    paths: list[Path] = []
    if target in ("godot", "all"):
        dest = out_root / "godot" if target == "all" else out_root
        paths += [dest / f"{name}.tres", *(dest / f"{name}_{ch}.png" for ch in CANONICAL_CHANNELS)]
    if target in ("web", "all"):
        dest = out_root / "web" if target == "all" else out_root
        ext = "webp" if webp else "png"
        paths += [dest / f"{name}.material.json",
                  *(dest / f"{name}_{ch}.{ext}" for ch in CANONICAL_CHANNELS if ch != "sss")]
    if target in ("blender", "all"):
        dest = out_root / "blender" if target == "all" else out_root
        paths += [dest / f"{name}.blender.json",
                  *(dest / f"T_{_camel_name(name)}_{suffix}.png" for suffix, _ in BLENDER_MAPS.values())]
    if run_qa:
        paths += [out_root / "qa" / "contact_sheet.png", out_root / "qa" / "tile_2x2.png"]
    return paths


def _check_report_dest(dest: Path, ptex_file: Path, artifacts: list[Path]) -> None:
    """Refuse a report destination that would overwrite the source or an exported artifact."""
    if dest.is_symlink():
        raise ValueError(f"report path must not be a symlink: {dest}")
    if dest.is_dir():
        raise ValueError(f"report path is a directory: {dest}")
    for label, other in (("source .ptex", ptex_file), *(("exported artifact", fp) for fp in artifacts)):
        if dest == other or (dest.exists() and other.exists() and dest.samefile(other)):
            raise ValueError(f"report path collides with {label}: {other}")


def bake_material(
    ptex_path: str | Path,
    out_dir: str | Path,
    *,
    target: str = "godot",
    size: int = 1024,
    name: str | None = None,
    res_prefix: str | None = None,
    report_path: str | Path | None = None,
    godot_bin: str | None = None,
    run_qa: bool = False,
    webp: bool = False,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Validate, GPU-bake via Material Maker 1.8, verify maps, and emit target bundles."""
    if target not in ("godot", "web", "blender", "all"):
        raise ValueError(f"Unsupported target {target!r}; expected godot, web, blender, or all")
    res_prefix = _normalize_res_prefix(res_prefix)
    ptex_file = Path(ptex_path).resolve()
    out_root = Path(out_dir).resolve()
    mat_name = re.sub(r"[^A-Za-z0-9_-]+", "_", name or ptex_file.stem).strip("_") or "material"
    # resolve() follows symlinks, so check the path as given first.
    if report_path and Path(report_path).is_symlink():
        raise ValueError(f"report path must not be a symlink: {report_path}")
    report_dest = Path(report_path).resolve() if report_path else (out_root / "export_report.json")
    _check_report_dest(
        report_dest, ptex_file, _planned_artifacts(out_root, mat_name, target, webp=webp, run_qa=run_qa)
    )
    out_root.mkdir(parents=True, exist_ok=True)

    # Hash, validate and bake the same bytes even if the source changes meanwhile.
    raw = ptex_file.read_bytes()
    source_sha = hashlib.sha256(raw).hexdigest()
    doc = parse_lenient_json(raw.decode("utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"{ptex_file}: .ptex root must be a JSON object")
    cat = Catalog()
    val = validate_ptex(doc, cat)
    findings = list(val["findings"])
    report: dict[str, Any] = {
        "provenance": "validation_failed",
        "source_sha256": source_sha,
        "name": mat_name,
        "target": target,
        "size": size,
        "files": [],
        "findings": findings,
    }
    nodes = doc.get("nodes")
    for node in nodes if isinstance(nodes, list) else ():
        material_type = node.get("type") if isinstance(node, dict) else None
        if isinstance(material_type, str) and material_type in MATERIAL_OUTPUT_TYPES and material_type != "material":
            findings.append({
                "severity": "error",
                "code": "UNSUPPORTED_MATERIAL_VARIANT",
                "object": str(node.get("name", mat_name)),
                "detail": f"static ORM export does not support {material_type!r}",
            })
    if any(f["severity"] == "error" for f in findings):
        _write_report(report, out_root, report_dest, ptex_file)
        return report

    scalars = _material_scalars(doc)

    with tempfile.TemporaryDirectory(prefix="mm_bake_stage_") as tmp:
        stage = Path(tmp)
        stage_in = stage / "_input"
        stage_in.mkdir()
        staged_ptex = stage_in / f"{ptex_file.stem}.ptex"
        staged_ptex.write_bytes(raw)
        # Material Maker resolves this variable to the folder of the .ptex, so keep its assets reachable.
        if b"%PROJECT_PATH%" in raw:
            for fp in ptex_file.parent.iterdir():
                if fp.name != staged_ptex.name:
                    (stage_in / fp.name).symlink_to(fp)
        backend_res = run_export(staged_ptex, stage, size=size, target="Godot/Godot 4 ORM", timeout=timeout)
        report["provenance"] = "real_run"
        report["backend"] = {
            "attempts": backend_res["attempts"],
            "stopped_after_done": backend_res["stopped_after_done"],
        }
        staged = _collect_staged_maps(stage, ptex_file.stem)
        # Opacity alone writes no PNG: Material Maker packs it into the albedo map.
        if not staged and any(wired for channel, wired in scalars["wired"].items() if channel != "opacity"):
            raise BackendError("Material Maker export finished without any output PNG maps")

        check_pixels = run_qa or (webp and target in ("web", "all"))
        png_findings = _verify_png_maps(staged, size, check_pixels=check_pixels)
        if "orm" in staged and not any(f["severity"] == "error" for f in png_findings):
            png_findings.extend(_apply_orm_scalars(staged["orm"], scalars))
        findings.extend(png_findings)
        if any(f["severity"] == "error" for f in png_findings):
            _write_report(report, out_root, report_dest, ptex_file)
            return report

        if "sss" in staged:
            for bundle in ("web", "blender"):
                if target in (bundle, "all"):
                    findings.append({
                        "severity": "note",
                        "code": "UNSUPPORTED_CHANNEL_TARGET",
                        "object": bundle,
                        "detail": f"sss texture omitted from {bundle} bundle",
                    })

        records = report["files"]
        tres_path: Path | None = None
        if target in ("godot", "all"):
            gdir = out_root / "godot" if target == "all" else out_root
            grecs, tres_path = _write_godot_bundle(staged, gdir, out_root, mat_name, scalars, res_prefix)
            records.extend(grecs)
        if target in ("web", "all"):
            wdir = out_root / "web" if target == "all" else out_root
            wrecs, _ = _write_web_bundle(staged, wdir, out_root, mat_name, scalars, size, webp)
            records.extend(wrecs)
        if target in ("blender", "all"):
            bdir = out_root / "blender" if target == "all" else out_root
            records.extend(_write_blender_bundle(staged, bdir, out_root, mat_name, scalars))

        godot_check: dict[str, Any] | None = None
        if godot_bin is not None:
            if tres_path is None:
                godot_check = {"checked": False, "ok": False, "detail": "--godot requires a godot or all target"}
            else:
                godot_check = verify_godot_tres(tres_path, godot_bin=godot_bin, res_prefix=res_prefix)
            if not godot_check["ok"]:
                findings.append(
                    {
                        "severity": "error",
                        "code": "GODOT_TRES_LOAD_FAIL",
                        "object": tres_path.name if tres_path else mat_name,
                        "detail": godot_check["detail"],
                    }
                )

        qa_info: dict[str, Any] | None = None
        if run_qa and staged.keys() - {"sss"}:
            from .qa import generate_qa

            qa_dir = out_root / "qa"
            qa_info = generate_qa(staged, qa_dir, prefix=mat_name)
            for key in ("contact_sheet", "tile_2x2"):
                fp = Path(qa_info[key])
                if fp.is_file():
                    records.append(_file_record(out_root, fp))
            for note in qa_info.get("notes", []):
                code, _, detail = note.partition(":")
                findings.append(
                    {
                        "severity": "note",
                        "code": code.strip() or "QA_NOTE",
                        "object": "qa",
                        "detail": detail.strip() or note,
                    }
                )

    report["godot_check"] = godot_check
    report["qa"] = qa_info
    _write_report(report, out_root, report_dest, ptex_file)
    return report


def _write_report(report: dict[str, Any], out_root: Path, dest: Path, ptex_file: Path) -> Path:
    _check_report_dest(dest, ptex_file, [out_root / rec["path"] for rec in report["files"]])
    findings = report["findings"]
    errors = [f"{f['code']} [{f['object']}] {f['detail']}" for f in findings if f["severity"] == "error"]
    notes = [f"{f['code']} [{f['object']}] {f['detail']}" for f in findings if f["severity"] == "note"]
    report["errors"] = errors
    report["notes"] = notes
    report["verdict"] = "NO_SHIP" if errors else ("SHIP_WITH_NOTES" if notes else "SHIP")
    report["artifact_root"] = Path(os.path.relpath(out_root, dest.parent)).as_posix()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return dest
