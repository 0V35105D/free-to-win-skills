"""Strict file IO: RGBA arrays, JSON without surprises, hashes and safe relative paths."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

MAX_PIXELS = 64_000_000


class InputError(ValueError):
    """Bad input: printed as one JSON line, exit 1, nothing published."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_bytes(path: str | Path) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as err:
        raise InputError(f"cannot read {path}: {err.strerror or err}") from None


def decode_rgba(data: bytes, label: str) -> np.ndarray:
    """Image bytes -> uint8 (h, w, 4)."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise InputError(f"{label}: {image.width}x{image.height} is over {MAX_PIXELS} pixels")
            return np.array(image.convert("RGBA"), np.uint8)
    except (OSError, Image.DecompressionBombError) as err:
        raise InputError(f"{label}: not a readable image ({err})") from None


def load_rgba(path: str | Path) -> np.ndarray:
    return decode_rgba(read_bytes(path), str(path))


def png_bytes(pixels: np.ndarray) -> bytes:
    """(h, w, 4) or (h, w) uint8 -> deterministic PNG bytes. RGB under alpha 0 is zeroed."""
    pixels = np.asarray(pixels)
    if pixels.dtype != np.uint8:
        raise TypeError("png_bytes needs uint8 pixels")
    if pixels.ndim == 3:
        pixels = pixels.copy()
        pixels[pixels[..., 3] == 0] = 0
    out = io.BytesIO()
    Image.fromarray(pixels).save(out, "PNG", optimize=False)
    return out.getvalue()


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate key {key!r}")
        out[key] = value
    return out


def _no_constants(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def read_json(path: str | Path) -> dict[str, Any]:
    """One JSON object: UTF-8, no duplicate keys, no NaN or Infinity."""
    try:
        doc = json.loads(read_bytes(path).decode("utf-8-sig"), object_pairs_hook=_no_duplicates,
                         parse_constant=_no_constants)
    except ValueError as err:
        raise InputError(f"{path}: {err}") from None
    if not isinstance(doc, dict):
        raise InputError(f"{path}: must hold one JSON object")
    return doc


def json_text(doc: Any) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def child_path(base: Path, relative: str, what: str) -> Path:
    """A POSIX path below ``base``; absolute paths, drives, backslashes and ``..`` are refused."""
    parts = relative.split("/")
    if not relative or "\\" in relative or ":" in relative or relative.startswith("/") or ".." in parts:
        raise InputError(f"{what}: {relative!r} must be a relative path below its own file")
    return base.joinpath(*parts)


def pinned_bytes(base: Path, ref: dict[str, Any], what: str) -> bytes:
    """Read ``ref['path']`` below ``base``; the bytes must match ``ref['sha256']``."""
    data = read_bytes(child_path(base, ref["path"], what))
    actual = sha256_bytes(data)
    if actual != ref["sha256"]:
        raise InputError(f"{what}: {ref['path']} has sha256 {actual[:12]}..., pinned {ref['sha256'][:12]}...")
    return data


def frame_files(directory: str | Path) -> list[Path]:
    """The PNG frames of a folder in name order."""
    files = sorted(Path(directory).glob("*.png"))
    if not files:
        raise InputError(f"{directory}: no .png frames")
    return files


def load_frames(directory: str | Path) -> tuple[list[str], np.ndarray]:
    """Names and one uint8 stack (n, h, w, 4) of equally sized frames."""
    files = frame_files(directory)
    frames = [load_rgba(path) for path in files]
    sizes = {frame.shape for frame in frames}
    if len(sizes) != 1:
        raise InputError(f"{directory}: frames have different sizes")
    return [path.stem for path in files], np.stack(frames)
