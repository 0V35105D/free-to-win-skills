"""The one OKLab implementation, plus hex colours."""
from __future__ import annotations

import re
from typing import Any, Iterable

import numpy as np

from .io import InputError

_HEX = re.compile(r"#?([0-9a-fA-F]{6})")
_TO_LMS = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                    [0.2119034982, 0.6806995451, 0.1073969566],
                    [0.0883024619, 0.2817188376, 0.6299787005]])
_TO_LAB = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                    [1.9779984951, -2.4285922050, 0.4505937099],
                    [0.0259040371, 0.7827717662, -0.8086757660]])


def parse_hex(text: str) -> tuple[int, int, int]:
    match = _HEX.fullmatch(text.strip()) if isinstance(text, str) else None
    if not match:
        raise InputError(f"{text!r} is not a #rrggbb colour")
    value = int(match.group(1), 16)
    return value >> 16, value >> 8 & 255, value & 255


def parse_hex_list(texts: Iterable[str]) -> np.ndarray:
    return np.array([parse_hex(text) for text in texts], np.uint8).reshape(-1, 3)


def to_hex(rgb: Any) -> str:
    return "#" + "".join(f"{int(round(float(v))):02x}" for v in rgb)


def to_oklab(rgb: Any) -> np.ndarray:
    """sRGB 0..255 (..., 3) -> OKLab float64 (..., 3)."""
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return np.cbrt(c @ _TO_LMS.T) @ _TO_LAB.T


def nearest(rgb: Any, palette: Any) -> tuple[np.ndarray, np.ndarray]:
    """Index of, and OKLab distance to, the closest palette colour for each (n, 3) colour."""
    lab, target = to_oklab(rgb).reshape(-1, 3), to_oklab(palette).reshape(-1, 3)
    best = np.zeros(len(lab), np.int64)
    distance = np.full(len(lab), np.inf)
    for index, entry in enumerate(target):
        d = np.sqrt(((lab - entry) ** 2).sum(-1))
        closer = d < distance
        best[closer], distance[closer] = index, d[closer]
    return best, distance
