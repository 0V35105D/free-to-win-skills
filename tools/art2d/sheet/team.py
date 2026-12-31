"""Team colours: turn one accent colour into grey plus a mask the game tints at run time."""
from __future__ import annotations

from typing import Any

import numpy as np

from ..core.colour import parse_hex, to_oklab
from ..core.io import InputError
from ..core.publish import check

MIN_CHROMA = 0.04  # OKLab chroma under which a pixel has no hue to match


def team_mask(rgba: np.ndarray, accent: str, *, hue_tolerance: float = 20.0
              ) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]], dict[str, Any]]:
    """(base, mask, checks, summary). Accent pixels, in every shade of the accent's hue, become grey in
    ``base`` and 255 in ``mask``. Tint with base.rgb * team colour where the mask is set; the brightest
    accent shade becomes white, so it shows the team colour itself."""
    target = to_oklab(parse_hex(accent))
    if np.hypot(target[1], target[2]) < MIN_CHROMA:
        raise InputError(f"accent {accent} is too grey to separate by hue")
    lab = to_oklab(rgba[..., :3])
    turn = np.degrees(np.arctan2(lab[..., 2], lab[..., 1]) - np.arctan2(target[2], target[1]))
    hue_gap = np.abs((turn + 180) % 360 - 180)
    visible = rgba[..., 3] > 0
    mask = visible & (hue_gap <= hue_tolerance) & (np.hypot(lab[..., 1], lab[..., 2]) >= MIN_CHROMA)
    base = rgba.copy()
    share = float(mask.sum() / max(1, visible.sum()))
    if mask.any():
        light = rgba[..., :3].astype(np.float64) @ np.array([0.2126, 0.7152, 0.0722])
        grey = np.round(light / light[mask].max() * 255)
        base[mask, :3] = grey[mask, None].astype(np.uint8)
    checks = [check("accent-found", bool(mask.any()), int(mask.sum()), "> 0"),
              check("accent-is-an-accent", share <= 0.9, round(share, 3), 0.9)]
    return base, mask.astype(np.uint8) * 255, checks, {"accent": accent, "maskedPx": int(mask.sum())}
