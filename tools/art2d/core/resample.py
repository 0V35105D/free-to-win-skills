"""Premultiplied resampling: transparent pixels never bleed their colour into an edge."""
from __future__ import annotations

import math

import numpy as np
from PIL import Image

from .io import MAX_PIXELS, InputError

FILTERS = {"nearest": Image.Resampling.NEAREST, "lanczos": Image.Resampling.LANCZOS}


def premultiply(rgba: np.ndarray) -> np.ndarray:
    """uint8 straight RGBA -> float32 RGBA (0..255) with colour scaled by alpha."""
    out = rgba.astype(np.float32)
    out[..., :3] *= out[..., 3:] / 255.0
    return out


def unpremultiply(pixels: np.ndarray) -> np.ndarray:
    alpha = np.clip(pixels[..., 3:], 0, 255)
    colour = np.where(alpha > 0.5, pixels[..., :3] * 255.0 / np.maximum(alpha, 1e-6), 0)
    return np.clip(np.floor(np.concatenate([colour, alpha], -1) + 0.5), 0, 255).astype(np.uint8)


def place(rgba: np.ndarray, scale: float, offset: tuple[float, float], size: tuple[int, int],
          sampling: str) -> np.ndarray:
    """Draw ``rgba`` on a transparent ``size`` canvas with out = in * scale + offset."""
    width, height = size
    h, w = rgba.shape[:2]
    left, top = -offset[0] / scale, -offset[1] / scale
    right, bottom = left + width / scale, top + height / scale
    pad = [max(0, math.ceil(-left)), max(0, math.ceil(-top)), max(0, math.ceil(right - w)),
           max(0, math.ceil(bottom - h))]
    if (w + pad[0] + pad[2]) * (h + pad[1] + pad[3]) > MAX_PIXELS:
        raise InputError("the transform needs too large a canvas; check scale and offset")
    source = np.pad(rgba, ((pad[1], pad[3]), (pad[0], pad[2]), (0, 0)))
    box = (left + pad[0], top + pad[1], min(right + pad[0], source.shape[1]), min(bottom + pad[1], source.shape[0]))
    if sampling == "nearest":
        return np.array(Image.fromarray(source).resize(size, FILTERS["nearest"], box=box))
    planes = premultiply(source)
    out = [np.asarray(Image.fromarray(planes[..., c].copy()).resize(size, FILTERS[sampling], box=box))
           for c in range(4)]
    return unpremultiply(np.stack(out, -1))
