"""Enlarged pixel art -> its true 1x sprite, or a refusal when there is no pixel grid to recover."""
from __future__ import annotations

from typing import Any

import numpy as np

from ..core.colour import nearest, to_hex, to_oklab
from ..core.io import InputError
from ..core.publish import check
from ..core.regions import bbox, border_connected
from ..matte.key import estimate_key

CELL_MIN, CELL_MAX = 3.0, 80.0
KEY_DISTANCE = 70.0   # RGB distance that is still backdrop, when joined to the border
PURE = 0.05           # OKLab distance to its cell colour at which a pixel counts as pure
MIN_PURITY = 0.85     # share of pure pixels inside the cells
MIN_GRID = 0.4        # contrast of colour change on the grid lines against between them, -1..1
MIN_STEP = 8.0        # levels; a grid whose strongest step is smaller is a banded gradient
NOISE = 10.0          # levels of change per pixel that detection ignores
MERGE_GAP = 0.03      # OKLab distance under which two cell colours are one colour
MAX_LOCK_SHIFT = 0.15  # OKLab distance a locked palette may move a cell colour


def _steps(rgb: np.ndarray, valid: np.ndarray, axis: int) -> np.ndarray:
    """Strongest channel change onto each pixel from the one before it, 0 for invalid pairs; first index along
    ``axis``."""
    a, ok = np.moveaxis(rgb, axis, 0), np.moveaxis(valid, axis, 0)
    out = np.zeros(ok.shape, np.float32)
    out[1:] = np.abs(a[1:] - a[:-1]).max(-1) * (ok[1:] & ok[:-1])
    return out


def _contrast(profile: np.ndarray, cell: float, phase: float) -> float:
    """(on - off) / (on + off) for the mean change on the grid lines and between them."""
    at = np.arange(len(profile))
    on = np.abs((at - phase + cell / 2) % cell - cell / 2) <= 0.75
    if on.all() or not on.any() or profile.sum() <= 0:
        return 0.0
    high, low = profile[on].mean(), profile[~on].mean()
    return float((high - low) / (high + low))


def _best_phase(profile: np.ndarray, cell: float, step: float) -> float:
    return float(max(np.arange(0, cell, step), key=lambda phase: _contrast(profile, cell, phase)))


def find_cell(profile: np.ndarray) -> tuple[float, float, float]:
    """(cell, phase, strength) of the largest cell whose lines explain nearly all that the best one does."""
    at = np.flatnonzero(profile)
    if len(at) < 2:
        return 0.0, 0.0, 0.0
    weight = profile[at]
    span = max(64, at[-1] - at[0])
    ratio = 1 + 0.4 / span
    cells = CELL_MIN * ratio ** np.arange(int(np.log(min(CELL_MAX, span / 2 + 1) / CELL_MIN) / np.log(ratio)) + 1)
    found = []
    for cell in cells:
        bins = max(6, int(round(cell * 2)))
        hist = np.bincount((at % cell / cell * bins).astype(int) % bins, weight, bins)
        window = hist + np.roll(hist, 1) + np.roll(hist, -1)
        peak = int(window.argmax())
        chance = 3 / bins
        found.append(((window[peak] / weight.sum() - chance) / (1 - chance), cell, (peak + 0.5) / bins * cell))
    scores = np.array([item[0] for item in found])
    index = int(np.flatnonzero(scores >= 0.9 * scores.max())[-1])
    # settle on the best fit of that peak
    near = [item for item in found if abs(item[1] / found[index][1] - 1) < 0.03]
    score, cell, phase = max(near)
    if abs(cell - round(cell)) * (at[-1] - at[0]) / cell < 1.5:  # a whole cell that fits is the simpler reading
        cell = float(round(cell))
        phase = _best_phase(profile, cell, 0.5)
    return float(cell), float(phase), float(score)


def _lines(cell: float, phase: float, low: int, high: int) -> np.ndarray:
    first = int(np.floor((low - phase) / cell + 0.25))
    last = int(np.ceil((high - phase) / cell - 0.25))
    return phase + cell * np.arange(first, last + 1)


def _sample(rgb: np.ndarray, background: np.ndarray, xs: np.ndarray, ys: np.ndarray
            ) -> tuple[np.ndarray, np.ndarray, float]:
    """Median colour of the inner part of every cell, its opacity, and the mean purity of opaque cells."""
    height, width = background.shape
    lab = to_oklab(rgb)
    colour = np.zeros((len(ys) - 1, len(xs) - 1, 3), np.uint8)
    opaque = np.zeros(colour.shape[:2], bool)
    purity = []
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            mx, my = (max(0.5, 0.2 * (edge[k + 1] - edge[k])) for edge, k in ((xs, i), (ys, j)))
            x0, x1 = max(0, round(xs[i] + mx)), min(width, round(xs[i + 1] - mx))
            y0, y1 = max(0, round(ys[j] + my)), min(height, round(ys[j + 1] - my))
            keep = ~background[y0:y1, x0:x1]
            if keep.size == 0 or keep.mean() <= 0.5:
                continue
            block = rgb[y0:y1, x0:x1][keep]
            middle = np.median(block, axis=0)
            colour[j, i], opaque[j, i] = np.round(middle), True
            purity.append((np.sqrt(((lab[y0:y1, x0:x1][keep] - to_oklab(middle)) ** 2).sum(-1)) <= PURE).mean())
    return colour, opaque, float(np.mean(purity)) if purity else 0.0


def merge_palette(colours: np.ndarray, count: int, gap: float = MERGE_GAP) -> np.ndarray:
    """Merge cell colours closest pair first, down to ``count``; pairs under ``gap`` always merge.

    The more frequent colour of a pair survives unchanged, so no blend is invented, and a rare colour
    far from every other (an eye) outlives common near-duplicates.
    """
    unique, weight = np.unique(colours.reshape(-1, 3), axis=0, return_counts=True)
    if len(unique) > 4096:
        raise InputError(f"{len(unique)} cell colours: this is not pixel art")
    lab = to_oklab(unique)
    distance = np.sqrt(((lab[:, None] - lab[None]) ** 2).sum(-1))
    np.fill_diagonal(distance, np.inf)
    alive = len(unique)
    keep = np.ones(alive, bool)
    while alive > 1:
        a, b = divmod(int(distance.argmin()), len(unique))
        if alive <= count and distance[a, b] >= gap:
            break
        winner, loser = (a, b) if weight[a] >= weight[b] else (b, a)
        weight[winner] += weight[loser]
        keep[loser] = False
        distance[loser] = distance[:, loser] = np.inf
        alive -= 1
    return unique[keep]


def snap(rgba: np.ndarray, *, key: str = "auto", cell: float | None = None, colours: int = 32,
         palette: np.ndarray | None = None, min_purity: float = MIN_PURITY, min_grid: float = MIN_GRID
         ) -> tuple[np.ndarray, list[dict[str, Any]], dict[str, Any]]:
    """1x RGBA sprite with binary alpha, the checks, and what was measured."""
    rgb = rgba[..., :3].astype(np.float32)
    if (rgba[..., 3] < 128).mean() > 0.01:
        background = rgba[..., 3] < 128
    else:
        # only backdrop joined to the border is removed: key-like colours inside the art stay
        background = border_connected(estimate_key(rgba, key).distance(rgb) < KEY_DISTANCE)
    box = bbox(~background)
    if box is None:
        raise InputError("the picture has no figure on its backdrop")
    figure = ~background
    # the silhouette counts as a step too: backdrop is one flat colour with its own strong fourth channel
    drawn = np.concatenate([np.where(background[..., None], 0, rgb), background[..., None] * 255.0], -1)
    axes = []
    for axis, low, high in ((1, box[0], box[2]), (0, box[1], box[3])):
        steps = _steps(drawn, np.ones(background.shape, bool), axis)
        outline = np.where(steps > NOISE, steps, 0).sum(1)
        outline = np.maximum(outline - np.median(outline[low:high]), 0)
        if cell is None:
            size, phase, _ = find_cell(outline)
        else:
            size, phase = float(cell), _best_phase(outline, float(cell), 0.25)
        inner = _steps(rgb, figure, axis)[low:high]
        if inner.max() == 0:  # a flat figure has only its silhouette to judge
            grid = _contrast(steps.sum(1)[max(0, low - 1):high + 1], size, phase - max(0, low - 1)) if size else 0.0
        elif size == 0 or inner.max() < MIN_STEP:
            grid = 0.0
        else:
            grid = _contrast(inner.sum(1), size, phase - low)
        axes.append({"cell": size, "phase": phase, "low": low, "high": high, "grid": grid})
    grid = min(axis["grid"] for axis in axes)
    checks = [check("pixel-grid", grid >= min_grid, round(grid, 3), min_grid)]
    summary: dict[str, Any] = {"cell": [round(axis["cell"], 3) for axis in axes]}
    if checks[0]["status"] == "fail":
        return np.zeros((1, 1, 4), np.uint8), checks, summary
    xs, ys = (_lines(axis["cell"], axis["phase"], axis["low"], axis["high"]) for axis in axes)
    colour, opaque, purity = _sample(rgb, background, xs, ys)
    checks.append(check("cell-purity", purity >= min_purity, round(purity, 3), min_purity))
    if any(item["status"] == "fail" for item in checks) or not opaque.any():
        return np.zeros((1, 1, 4), np.uint8), checks, summary
    cells = colour[opaque]
    if palette is None:
        palette = merge_palette(cells, colours)
        index, _ = nearest(cells, palette)
    else:
        index, shift = nearest(cells, palette)
        checks.append(check("palette-lock-shift", float(shift.max()) <= MAX_LOCK_SHIFT,
                            round(float(shift.max()), 3), MAX_LOCK_SHIFT))
    sprite = np.zeros((*opaque.shape, 4), np.uint8)
    sprite[opaque, :3], sprite[opaque, 3] = np.asarray(palette)[index], 255
    x0, y0, x1, y1 = bbox(opaque)
    used = np.unique(index)
    summary |= {"size": [x1 - x0, y1 - y0], "palette": [to_hex(palette[i]) for i in used]}
    return sprite[y0:y1, x0:x1], checks, summary
