"""Visual QA contact sheets, 2x2 tiling checks, and fail-closed report verification (Class 0)."""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from pathlib import Path
from typing import Any

from .export import _camel_name, inspect_png_header

CELL_SIZE = 256
LABEL_H = 22
BACKGROUND = (18, 20, 24)
TEXT = (225, 229, 235)
STEEP_NORMAL_DEG = 35.0
SPECK_MIN_COUNT = 3


def _pillow() -> tuple[Any, Any]:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise RuntimeError("Pillow is required for QA sheets (run via `uv run --group art2d ...` or install Pillow)") from exc
    return Image, ImageDraw


def _load_rgb(path: Path) -> Any:
    Image, _ = _pillow()
    try:
        with Image.open(path) as raw:
            return raw.convert("RGB")
    except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def _channel_stats(im: Any) -> str:
    from PIL import ImageStat

    st = ImageStat.Stat(im)
    lo, hi = im.getextrema() if isinstance(im.getextrema()[0], (int, float)) else (min(x[0] for x in im.getextrema()), max(x[1] for x in im.getextrema()))
    mean = sum(st.mean) / len(st.mean)
    return f"min={int(lo)} mean={mean:.1f} max={int(hi)}"


def _normal_mean_tilt_deg(normal: Any) -> float:
    """Exact mean tilt away from +Z; it depends only on blue, so its histogram is enough."""
    hist = normal.getchannel("B").histogram()
    total = sum(n * math.degrees(math.acos(max(-1.0, min(1.0, v / 127.5 - 1.0)))) for v, n in enumerate(hist))
    return total / sum(hist)


def _count_black_specks(im: Any) -> int:
    """Count pixels with luma < 8 whose 4-neighbors are all > 80, wrapping at edges because maps tile."""
    from PIL import ImageChops

    luma = im.convert("L")
    specks = luma.point([255 if v < 8 else 0 for v in range(256)])
    bright = luma.point([255 if v > 80 else 0 for v in range(256)])
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        specks = ImageChops.darker(specks, ImageChops.offset(bright, dx, dy))
    return specks.histogram()[255]


_SRGB_TO_LINEAR = [
    (v / 255.0 / 12.92) if v <= 10 else ((v / 255.0 + 0.055) / 1.055) ** 2.4
    for v in range(256)
]


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (p / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return sorted_vals[lo]
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _albedo_metrics(albedo_im: Any, orm_im: Any | None = None) -> dict[str, float | None]:
    """Compute descriptive-only Rec.709 albedo luma, HSV saturation, and macro std metrics."""
    Image, _ = _pillow()
    raw = albedo_im.tobytes()
    total = albedo_im.width * albedo_im.height
    step = max(1, total // 65536)

    orm_bytes: bytes | None = None
    if orm_im is not None:
        matched_orm = orm_im if orm_im.size == albedo_im.size else orm_im.resize(albedo_im.size, Image.Resampling.NEAREST)
        orm_bytes = matched_orm.tobytes()

    lumas: list[float] = []
    sats: list[float] = []
    lin_sum = 0.0
    metal_sum = 0.0
    metal_count = 0
    diel_sum = 0.0
    diel_count = 0

    for idx in range(0, total, step):
        o = idx * 3
        r, g, b = raw[o], raw[o + 1], raw[o + 2]
        luma = 0.2126 * r + 0.7152 * g + 0.0722 * b
        lumas.append(luma)
        lin_sum += 0.2126 * _SRGB_TO_LINEAR[r] + 0.7152 * _SRGB_TO_LINEAR[g] + 0.0722 * _SRGB_TO_LINEAR[b]
        hi = r if r >= g and r >= b else (g if g >= b else b)
        lo = r if r <= g and r <= b else (g if g <= b else b)
        sats.append(0.0 if hi == 0 else (hi - lo) / hi)
        if orm_bytes is not None:
            if orm_bytes[o + 2] > 127:
                metal_count += 1
                metal_sum += luma
            else:
                diel_count += 1
                diel_sum += luma

    n = len(lumas)
    lumas.sort()
    sats.sort()
    down = albedo_im.resize((16, 16), Image.Resampling.BOX)
    db = down.tobytes()
    box_lumas = [0.2126 * db[i] + 0.7152 * db[i + 1] + 0.0722 * db[i + 2] for i in range(0, len(db), 3)]
    box_mean = sum(box_lumas) / len(box_lumas)
    box_std = math.sqrt(sum((v - box_mean) ** 2 for v in box_lumas) / len(box_lumas))

    return {
        "albedo_srgb_luma_mean": round(sum(lumas) / n, 2),
        "albedo_srgb_luma_p05": round(_percentile(lumas, 5.0), 2),
        "albedo_srgb_luma_p95": round(_percentile(lumas, 95.0), 2),
        "albedo_linear_luma_mean": round(lin_sum / n, 4),
        "albedo_sat_mean": round(sum(sats) / n, 4),
        "albedo_sat_p95": round(_percentile(sats, 95.0), 4),
        "albedo_box16_luma_std": round(box_std, 2),
        "albedo_srgb_luma_mean_metallic": round(metal_sum / metal_count, 2) if metal_count else None,
        "albedo_srgb_luma_mean_dielectric": round(diel_sum / diel_count, 2) if diel_count else None,
    }


def _measure(loaded: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Full-resolution relief, artifact, and descriptive albedo metrics; absent sources yield None."""
    notes: list[str] = []
    tilt = round(_normal_mean_tilt_deg(loaded["normal"]), 3) if "normal" in loaded else None
    if tilt is not None and tilt > STEEP_NORMAL_DEG:
        notes.append(f"STEEP_NORMAL_MAP: mean tilt {tilt:.1f} deg exceeds {STEEP_NORMAL_DEG:.0f} deg")

    sources = {}
    if "albedo" in loaded:
        sources["albedo"] = loaded["albedo"]
    if "orm" in loaded:
        sources["roughness"] = loaded["orm"].getchannel("G")
    by_channel = {ch: _count_black_specks(im) for ch, im in sources.items()}
    count = sum(by_channel.values()) if sources else None
    fraction = count / sum(im.width * im.height for im in sources.values()) if sources else None
    if count is not None and count >= SPECK_MIN_COUNT:
        detail = ", ".join(f"{ch}={n}" for ch, n in by_channel.items())
        notes.append(f"ISOLATED_BLACK_SPECKS: {count} isolated black pixels ({detail})")

    if "albedo" in loaded:
        albedo_stats = _albedo_metrics(loaded["albedo"], loaded.get("orm"))
    else:
        albedo_stats = {
            "albedo_srgb_luma_mean": None,
            "albedo_srgb_luma_p05": None,
            "albedo_srgb_luma_p95": None,
            "albedo_linear_luma_mean": None,
            "albedo_sat_mean": None,
            "albedo_sat_p95": None,
            "albedo_box16_luma_std": None,
            "albedo_srgb_luma_mean_metallic": None,
            "albedo_srgb_luma_mean_dielectric": None,
        }

    return {
        "normal_mean_tilt_deg": tilt,
        "black_speck_count": count,
        "black_speck_fraction": fraction,
        "black_specks_by_channel": by_channel,
        **albedo_stats,
    }, notes


def _discover_maps(folder: Path, prefix: str | None = None) -> dict[str, Path]:
    """Pick one map per channel; a symlinked map is refused so no file outside `folder` is read."""
    folder = folder.resolve()
    found: dict[str, Path] = {}
    files = sorted(fp for fp in folder.iterdir() if fp.is_file())
    blender_stem = f"T_{_camel_name(prefix)}" if prefix is not None else None
    for ch, suffixes, blender_suffix in (
        ("albedo", ("_albedo.png", "_albedo.webp"), "_BC.png"),
        ("orm", ("_orm.png", "_orm.webp"), "_ORM.png"),
        ("normal", ("_normal.png", "_normal.webp"), "_N.png"),
        ("height", ("_height.png", "_heightmap.png", "_height.webp"), "_H.png"),
        ("emission", ("_emission.png", "_emission.webp"), "_E.png"),
    ):
        for fp in files:
            if prefix is None:
                matches = fp.name.endswith((*suffixes, blender_suffix))
            else:
                matches = fp.name == f"{blender_stem}{blender_suffix}" or any(
                    fp.name == prefix + sfx for sfx in suffixes
                )
            if matches:
                if fp.is_symlink() or not fp.resolve().is_relative_to(folder):
                    raise ValueError(f"Refusing symlinked map: {fp}")
                found[ch] = fp
                break
    return found


def generate_qa(
    maps: dict[str, Path],
    out_dir: str | Path,
    *,
    prefix: str = "material",
    cell_size: int = CELL_SIZE,
) -> dict[str, Any]:
    """Render contact_sheet.png (including split ORM R/G/B) and tile_2x2.png, plus metrics and notes."""
    if not maps:
        raise ValueError("No texture maps supplied for QA generation")
    channels = ("albedo", "normal", "orm", "height", "emission")
    renderable = [ch for ch in channels if maps.get(ch) and maps[ch].is_file()]
    if not renderable:
        raise ValueError("No QA-renderable channels found")

    Image, ImageDraw = _pillow()
    dest = Path(out_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    loaded: dict[str, Any] = {ch: _load_rgb(maps[ch]) for ch in renderable}
    metrics, notes = _measure(loaded)
    small_maps = {ch: im.resize((cell_size, cell_size)) for ch, im in loaded.items()}

    tiles: list[tuple[str, Any, str]] = []
    for ch in renderable:
        im = loaded[ch]
        if ch == "albedo" and metrics["albedo_srgb_luma_mean"] is not None:
            st_txt = (
                f"luma={metrics['albedo_srgb_luma_mean']:.1f} "
                f"[{metrics['albedo_srgb_luma_p05']:.0f}..{metrics['albedo_srgb_luma_p95']:.0f}] "
                f"sat={metrics['albedo_sat_mean']:.2f}"
            )
        else:
            st_txt = _channel_stats(im)
        tiles.append((ch.upper(), small_maps[ch], st_txt))
        if ch == "orm":
            r, g, b = im.split()
            sr, sg, sb = small_maps[ch].split()
            for label, band, sband in (
                ("AO (ORM.R)", r, sr),
                ("ROUGH (ORM.G)", g, sg),
                ("METAL (ORM.B)", b, sb),
            ):
                tiles.append((label, sband.convert("RGB"), _channel_stats(band)))
    tiles.append(("LIT PREVIEW", _lit_preview(small_maps, cell_size), "approx PBR"))

    cols = min(4, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_size, rows * (cell_size + LABEL_H)), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    stats_out: dict[str, str] = {}
    for idx, (label, img, st_txt) in enumerate(tiles):
        cx = (idx % cols) * cell_size
        cy = (idx // cols) * (cell_size + LABEL_H)
        draw.text((cx + 6, cy + 4), f"{label}  {st_txt}", fill=TEXT)
        sheet.paste(img, (cx, cy + LABEL_H))
        stats_out[label] = st_txt
    contact_path = dest / "contact_sheet.png"
    sheet.save(contact_path)

    # 2x2 tiled repeat to expose tiling edges; each repeat scales with the bake resolution.
    tile_sources = [k for k in ("albedo", "normal", "emission") if k in loaded]
    if not tile_sources:
        tile_sources = [next(iter(loaded.keys()))]
    bake_size = max(max(loaded[k].size) for k in tile_sources)
    tile_size = min(512, max(256, bake_size // 2))
    panel_px = tile_size * 2
    tile_img = Image.new("RGB", (len(tile_sources) * panel_px, panel_px + LABEL_H), BACKGROUND)
    tdraw = ImageDraw.Draw(tile_img)
    for pidx, key in enumerate(tile_sources):
        ox = pidx * panel_px
        tdraw.text((ox + 6, 4), f"{key.upper()} 2x2 TILE", fill=TEXT)
        small = loaded[key].resize((tile_size, tile_size))
        for ry in range(2):
            for rx in range(2):
                tile_img.paste(small, (ox + rx * tile_size, LABEL_H + ry * tile_size))
    tile_path = dest / "tile_2x2.png"
    tile_img.save(tile_path)

    return {
        "contact_sheet": str(contact_path),
        "tile_2x2": str(tile_path),
        "prefix": prefix,
        "channels": stats_out,
        "metrics": metrics,
        "notes": notes,
    }


def generate_qa_from_dir(maps_dir: str | Path, out_dir: str | Path, *, prefix: str | None = None) -> dict[str, Any]:
    folder = Path(maps_dir).resolve()
    maps = _discover_maps(folder, prefix=prefix)
    if not maps:
        raise ValueError(f"No recognized PBR maps found in {folder}")
    return generate_qa(maps, out_dir, prefix=prefix or folder.name)


def _discover_bake(bake_dir: str | Path) -> tuple[Path, dict[str, Path]]:
    """Return the resolved bake directory and its maps, preferring the canonical ones in godot/."""
    root = Path(bake_dir).resolve()
    godot = root / "godot"
    if godot.is_symlink() or not godot.resolve().is_relative_to(root):
        raise ValueError(f"Refusing symlinked map directory: {godot}")
    found = next((m for d in (godot, root) if d.is_dir() and (m := _discover_maps(d))), None)
    if not found:
        raise ValueError(f"No recognized PBR maps found in {root}")
    return root, found


def _lit_preview(maps: dict[str, Any], tile: int) -> Any:
    """Shade tile-sized RGB maps with one upper-left key light plus ambient (Lambert + Blinn-Phong)."""
    Image, _ = _pillow()

    def pixels(ch: str, default: tuple[int, int, int]) -> Any:
        data = maps[ch].tobytes() if ch in maps else bytes(default) * (tile * tile)
        return zip(data[::3], data[1::3], data[2::3])

    to_linear = _SRGB_TO_LINEAR
    to_srgb = [
        round(255 * (x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055))
        for x in (i / 4095 for i in range(4096))
    ]
    signed = [v / 127.5 - 1.0 for v in range(256)]
    # Energy-normalized Blinn-Phong equivalent to GGX alpha = roughness^2, with metallic-aware Schlick Fresnel.
    shininess = [2.0 / max(v / 255, 0.1) ** 4 - 2.0 for v in range(256)]
    spec_norm = [(s + 8.0) / (8.0 * math.pi) for s in shininess]

    lx, ly, lz = (c / math.hypot(-0.5, 0.6, 0.7) for c in (-0.5, 0.6, 0.7))  # OpenGL +Y points up the image.
    h_len = math.hypot(lx, ly, lz + 1.0)
    hx, hy, hz = lx / h_len, ly / h_len, (lz + 1.0) / h_len
    key, ambient = 1.0, 0.25

    out = bytearray()
    for (ar, ag, ab), (nr, ng, nb), (ao, rough, metal), (er, eg, eb) in zip(
        pixels("albedo", (188, 188, 188)),
        pixels("normal", (128, 128, 255)),
        pixels("orm", (255, 128, 0)),
        pixels("emission", (0, 0, 0)),
    ):
        nx, ny, nz = signed[nr], signed[ng], signed[nb]
        n_len = math.hypot(nx, ny, nz) or 1.0
        nx_u, ny_u, nz_u = nx / n_len, ny / n_len, nz / n_len
        ndotl = max(0.0, nx_u * lx + ny_u * ly + nz_u * lz)
        ndoth = max(0.0, nx_u * hx + ny_u * hy + nz_u * hz)
        m = metal / 255.0
        rough_f = rough / 255.0
        ao_f = ao / 255.0
        diffuse_weight = 1.0 - m
        diffuse = ambient * ao_f + key * ndotl
        spec_key = key * ndotl * spec_norm[rough] * (ndoth ** shininess[rough])
        env_spec = (0.12 + 0.33 * (0.5 + 0.5 * ny_u)) * ao_f * (1.0 - 0.45 * rough_f)
        fresnel = (1.0 - ndoth) ** 5
        for albedo, emission in ((ar, er), (ag, eg), (ab, eb)):
            c_lin = to_linear[albedo]
            f0 = 0.04 * (1.0 - m) + c_lin * m
            f_key = f0 + (1.0 - f0) * fresnel
            value = c_lin * diffuse * diffuse_weight + f_key * spec_key + f0 * env_spec + to_linear[emission]
            out.append(to_srgb[min(4095, max(0, int(value * 4095 + 0.5)))])
    return Image.frombytes("RGB", (tile, tile), bytes(out))


def compare_qa(
    before_dir: str | Path,
    after_dir: str | Path,
    out_png: str | Path,
    *,
    labels: tuple[str, str] = ("BEFORE", "AFTER"),
    tile: int = CELL_SIZE,
) -> dict[str, Any]:
    """Render a two-row before/after sheet of canonical maps plus a lit preview."""
    if type(tile) is not int or not (16 <= tile <= 1024):
        raise ValueError("tile must be an integer between 16 and 1024")
    bakes = [_discover_bake(bake_dir) for bake_dir in (before_dir, after_dir)]
    if Path(out_png).is_symlink():  # resolve() below would follow the link.
        raise ValueError(f"Refusing symlinked output path: {out_png}")
    out = Path(out_png).resolve()
    if out.is_dir():
        raise ValueError(f"Output path is a directory: {out_png}")
    if out.exists() and any(out.samefile(fp) for _, found in bakes for fp in found.values()):
        raise ValueError(f"Output would overwrite an input map: {out_png}")

    Image, ImageDraw = _pillow()
    columns = ("ALBEDO", "NORMAL", "AO", "ROUGHNESS", "HEIGHT", "LIT PREVIEW")
    row_h = LABEL_H + tile
    sheet = Image.new("RGB", (len(columns) * tile, LABEL_H + 2 * row_h), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    for col, name in enumerate(columns):
        draw.text((col * tile + 6, 4), name, fill=TEXT)

    all_metrics: list[dict[str, Any]] = []
    for row, (label, (root, found)) in enumerate(zip(labels, bakes, strict=True)):
        loaded = {ch: _load_rgb(fp) for ch, fp in found.items()}
        metrics, notes = _measure(loaded)
        all_metrics.append(metrics)

        small = {ch: im.resize((tile, tile)) for ch, im in loaded.items()}
        cells = {"ALBEDO": small.get("albedo"), "NORMAL": small.get("normal"), "HEIGHT": small.get("height")}
        if "orm" in small:
            cells["AO"], cells["ROUGHNESS"], _ = small["orm"].split()
        cells["LIT PREVIEW"] = _lit_preview(small, tile)

        tilt, specks = metrics["normal_mean_tilt_deg"], metrics["black_speck_count"]
        caption = [
            label,
            root.name,
            f"normal tilt {'n/a' if tilt is None else f'{tilt:.1f} deg'}",
            f"black specks {'n/a' if specks is None else specks}",
            *(note.split(":")[0] for note in notes),
        ]
        top = LABEL_H + row * row_h
        draw.text((6, top + 4), "  |  ".join(caption), fill=TEXT)
        for col, name in enumerate(columns):
            if cells.get(name) is None:
                draw.text((col * tile + 6, top + LABEL_H + 6), "(no map)", fill=TEXT)
            else:
                sheet.paste(cells[name], (col * tile, top + LABEL_H))

    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return {"output": str(out_png), "before_metrics": all_metrics[0], "after_metrics": all_metrics[1]}


def _positive_int(value: Any) -> bool:
    return type(value) is int and value > 0


def _inspect_webp_dimensions(path: Path) -> tuple[int, int]:
    """Parse a RIFF/WEBP container (VP8, VP8L, VP8X) and return (width, height) using stdlib only."""
    data = memoryview(path.read_bytes())
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError(f"{path.name}: invalid WebP header")
    (riff_size,) = struct.unpack_from("<I", data, 4)
    if riff_size < 12 or 8 + riff_size != len(data):
        raise ValueError(f"{path.name}: invalid or truncated WebP RIFF size")

    end = 8 + riff_size
    offset = 12
    dimensions: tuple[int, int] | None = None

    while offset < end:
        if end - offset < 8:
            raise ValueError(f"{path.name}: truncated WebP chunk header")
        chunk_id = bytes(data[offset : offset + 4])
        (chunk_size,) = struct.unpack_from("<I", data, offset + 4)
        payload_start = offset + 8
        payload_end = payload_start + chunk_size
        if payload_end > end:
            raise ValueError(f"{path.name}: truncated {chunk_id!r} chunk")
        payload = data[payload_start:payload_end]

        if offset == 12:
            if chunk_id == b"VP8 ":
                if chunk_size < 10:
                    raise ValueError(f"{path.name}: truncated VP8 frame header")
                if payload[0] & 0x01:
                    raise ValueError(f"{path.name}: VP8 frame is not a keyframe")
                if payload[3:6] != b"\x9d\x01\x2a":
                    raise ValueError(f"{path.name}: invalid VP8 start code")
                raw_w, raw_h = struct.unpack_from("<HH", payload, 6)
                w, h = raw_w & 0x3FFF, raw_h & 0x3FFF
                if w <= 0 or h <= 0:
                    raise ValueError(f"{path.name}: invalid VP8 dimensions {w}x{h}")
                dimensions = (w, h)
            elif chunk_id == b"VP8L":
                if chunk_size < 5:
                    raise ValueError(f"{path.name}: truncated VP8L header")
                if payload[0] != 0x2F:
                    raise ValueError(f"{path.name}: invalid VP8L signature")
                (bits,) = struct.unpack_from("<I", payload, 1)
                if (bits >> 29) & 0x7:
                    raise ValueError(f"{path.name}: unsupported VP8L version")
                w = (bits & 0x3FFF) + 1
                h = ((bits >> 14) & 0x3FFF) + 1
                if w <= 0 or h <= 0:
                    raise ValueError(f"{path.name}: invalid VP8L dimensions {w}x{h}")
                dimensions = (w, h)
            elif chunk_id == b"VP8X":
                if chunk_size != 10:
                    raise ValueError(f"{path.name}: invalid VP8X chunk size {chunk_size}")
                if (payload[0] & 0xC1) != 0 or payload[1:4] != b"\x00\x00\x00":
                    raise ValueError(f"{path.name}: invalid VP8X reserved flags")
                w = int.from_bytes(payload[4:7], "little") + 1
                h = int.from_bytes(payload[7:10], "little") + 1
                if w <= 0 or h <= 0 or w * h > 0xFFFFFFFF:
                    raise ValueError(f"{path.name}: invalid VP8X dimensions {w}x{h}")
                dimensions = (w, h)
            else:
                raise ValueError(f"{path.name}: unexpected first WebP chunk {chunk_id!r}")

        offset = payload_end + (chunk_size & 1)

    if dimensions is None:
        raise ValueError(f"{path.name}: missing WebP image header chunk")
    return dimensions


def _check_file(root: Path, rec: Any, index: int) -> list[str]:
    if not isinstance(rec, dict):
        return [f"INVALID_FILE: files[{index}] must be an object"]
    rel = rec.get("path")
    if not isinstance(rel, str) or not rel.strip():
        return [f"INVALID_PATH: files[{index}] requires a non-empty path"]
    if not _positive_int(rec.get("bytes")):
        return [f"INVALID_BYTES: {rel}"]
    digest = rec.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
        return [f"INVALID_SHA256: {rel}"]

    path = Path(rel)
    if path.is_absolute():
        return [f"UNSAFE_PATH: {rel}"]
    try:
        fp = (root / path).resolve()
        if fp == root or not fp.is_relative_to(root):
            return [f"UNSAFE_PATH: {rel}"]
    except (OSError, ValueError, RuntimeError):
        return [f"UNSAFE_PATH: {rel}"]

    is_png = path.suffix.lower() == ".png" or fp.suffix.lower() == ".png"
    is_webp = path.suffix.lower() == ".webp" or fp.suffix.lower() == ".webp"
    if is_png or is_webp or "width" in rec or "height" in rec:
        if not _positive_int(rec.get("width")) or not _positive_int(rec.get("height")):
            return [f"INVALID_DIMENSIONS: {rel} requires positive width and height"]

    errors: list[str] = []
    try:
        if not fp.is_file():
            return [f"MISSING_FILE: {rel}"]
        actual_bytes = fp.stat().st_size
        if actual_bytes == 0:
            return [f"EMPTY_FILE: {rel}"]
        if actual_bytes != rec["bytes"]:
            errors.append(f"SIZE_MISMATCH: {rel} expected {rec['bytes']} bytes got {actual_bytes}")
        if hashlib.sha256(fp.read_bytes()).hexdigest() != digest.lower():
            errors.append(f"HASH_MISMATCH: {rel}")
        if is_png:
            try:
                w, h = inspect_png_header(fp)
                if (w, h) != (rec["width"], rec["height"]):
                    errors.append(f"DIM_MISMATCH: {rel} expected {rec['width']}x{rec['height']} got {w}x{h}")
            except ValueError as exc:
                errors.append(f"INVALID_PNG: {rel} ({exc})")
        if is_webp:
            try:
                w, h = _inspect_webp_dimensions(fp)
                if (w, h) != (rec["width"], rec["height"]):
                    errors.append(f"DIM_MISMATCH: {rel} expected {rec['width']}x{rec['height']} got {w}x{h}")
            except ValueError as exc:
                errors.append(f"INVALID_WEBP: {rel} ({exc})")
    except OSError as exc:
        errors.append(f"UNREADABLE_FILE: {rel} ({exc})")
    return errors


def check_report(report_path: str | Path, source_ptex: str | Path | None = None) -> dict[str, Any]:
    """Fail-closed integrity check for an export_report.json and every recorded output artifact."""
    try:
        rpath = Path(report_path).resolve()
        if not rpath.is_file():
            return {"verdict": "NO_SHIP", "errors": [f"MISSING_REPORT: {rpath}"], "notes": []}
        report = json.loads(rpath.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError) as exc:
        return {"verdict": "NO_SHIP", "errors": [f"INVALID_REPORT: {exc}"], "notes": []}
    if not isinstance(report, dict):
        return {"verdict": "NO_SHIP", "errors": ["INVALID_REPORT: root is not an object"], "notes": []}

    errors: list[str] = []
    verdict = report.get("verdict")
    if verdict not in ("SHIP", "SHIP_WITH_NOTES", "NO_SHIP"):
        errors.append("INVALID_VERDICT: missing or unknown verdict")
    reported_errors = report.get("errors")
    if not isinstance(reported_errors, list) or not all(isinstance(e, str) for e in reported_errors):
        errors.append("INVALID_ERRORS: expected a list of strings")
    elif verdict == "NO_SHIP":
        errors.extend(reported_errors or ["REPORT_NO_SHIP"])
    elif reported_errors:
        errors.append("VERDICT_ERROR_MISMATCH: report has errors without NO_SHIP")
        errors.extend(reported_errors)

    notes = report.get("notes", [])
    if not isinstance(notes, list) or not all(isinstance(n, str) for n in notes):
        errors.append("INVALID_NOTES: expected a list of strings")
        notes = []

    provenance = report.get("provenance")
    if not isinstance(provenance, str):
        errors.append("INVALID_PROVENANCE: expected a string")
    elif verdict != "NO_SHIP" and provenance != "real_run":
        errors.append(f"INVALID_PROVENANCE: {provenance!r} cannot ship; expected 'real_run'")

    findings = report.get("findings", [])
    if not isinstance(findings, list) or not all(
        isinstance(f, dict) and isinstance(f.get("severity"), str) for f in findings
    ):
        errors.append("INVALID_FINDINGS: expected a list of objects with a string severity")
    elif verdict != "NO_SHIP" and any(f["severity"] == "error" for f in findings):
        errors.append("FINDING_VERDICT_MISMATCH: report has error findings without NO_SHIP")

    godot_check = report.get("godot_check")
    if godot_check is not None:
        godot_ok = godot_check.get("ok") if isinstance(godot_check, dict) else None
        if not isinstance(godot_ok, bool):
            errors.append("INVALID_GODOT_CHECK: expected an object with a boolean ok")
        if godot_ok is not True and verdict != "NO_SHIP":
            errors.append("GODOT_CHECK_FAILED: Godot check did not pass but report is not NO_SHIP")

    source_sha = report.get("source_sha256")
    if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", source_sha):
        errors.append("INVALID_SOURCE_SHA256: expected 64 hex characters")
    if source_ptex is not None:
        try:
            spath = Path(source_ptex).resolve()
            if not spath.is_file():
                errors.append(f"MISSING_SOURCE: {spath}")
            else:
                actual_sha = hashlib.sha256(spath.read_bytes()).hexdigest()
                if not isinstance(source_sha, str) or source_sha.lower() != actual_sha:
                    errors.append(f"SOURCE_HASH_MISMATCH: report={source_sha} actual={actual_sha}")
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(f"UNREADABLE_SOURCE: {exc}")

    artifact_root = report.get("artifact_root", ".")
    files = report.get("files")
    if not isinstance(artifact_root, str) or not artifact_root.strip():
        errors.append("INVALID_ARTIFACT_ROOT: expected a non-empty string")
    elif "\0" in artifact_root or Path(artifact_root).is_absolute() or re.match(r"[A-Za-z]:|\\", artifact_root):
        errors.append(f"INVALID_ARTIFACT_ROOT: {artifact_root!r} must be a relative path")
    elif not isinstance(files, list) or not files:
        errors.append("EMPTY_OUTPUTS: report records no output files")
    else:
        try:
            root = (rpath.parent / artifact_root).resolve()
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(f"INVALID_ARTIFACT_ROOT: {exc}")
        else:
            for index, rec in enumerate(files):
                errors.extend(_check_file(root, rec, index))

    if errors:
        verdict = "NO_SHIP"
    elif notes:
        verdict = "SHIP_WITH_NOTES"
    return {"verdict": verdict, "errors": errors, "notes": notes}
