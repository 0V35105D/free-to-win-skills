"""Sheet and frame-set checks: cell spill, empty cells, head ratio, duplicates and loop joins."""
from __future__ import annotations

from typing import Any

import numpy as np

from ..core.io import InputError
from ..core.publish import check
from ..core.regions import bbox, label
from ..core.resample import premultiply

SOLID = 128             # alpha from which a pixel is body, not glow
SPILL = 0.02            # share of a part that may lie over its cell line
HEAD_TOLERANCE = 0.18   # head-to-body ratio against the median frame
DUPLICATE = 0.004       # mean RGBA change (share of the figure) under which two frames are the same
WRAP_MAX = 2.5          # last-to-first change against the median step of a cycle


def split_sheet(sheet: np.ndarray, rows: int, cols: int) -> tuple[np.ndarray, list[dict[str, Any]]]:
    """Frames of an even grid, with checks for parts that cross a cell line, cut art and empty cells."""
    height, width = sheet.shape[:2]
    if rows < 1 or cols < 1 or height % rows or width % cols:
        raise InputError(f"a {width}x{height} sheet does not divide into {cols}x{rows} cells")
    ch, cw = height // rows, width // cols
    solid = sheet[..., 3] >= SOLID
    labels, count = label(solid)
    ys, xs = np.nonzero(solid)
    cell = ys // ch * cols + xs // cw
    per_cell = np.zeros((count + 1, rows * cols), np.int64)
    np.add.at(per_cell, (labels[ys, xs], cell), 1)
    area = per_cell.sum(1)
    over = area - per_cell.max(1)
    spill = np.flatnonzero(over > np.maximum(2, SPILL * area))
    cut = int(solid[0].sum() + solid[-1].sum() + solid[:, 0].sum() + solid[:, -1].sum())
    empty = np.flatnonzero(per_cell.sum(0) == 0).tolist()
    frames = sheet.reshape(rows, ch, cols, cw, 4).transpose(0, 2, 1, 3, 4).reshape(-1, ch, cw, 4)
    return frames, [check("cell-spill", len(spill) == 0, [int(over[i]) for i in spill[:8]], "no part over a cell line"),
                    check("sheet-edge", cut == 0, cut, 0),
                    check("empty-cells", not empty, empty, [])]


def head_ratio(frame: np.ndarray) -> float | None:
    """Widest solid run of the top quarter of the figure, as a share of the figure's height."""
    solid = frame[..., 3] >= SOLID
    box = bbox(solid)
    if box is None:
        return None
    top = solid[box[1]:box[1] + max(1, (box[3] - box[1]) // 4)]
    return float(top.sum(1).max() / (box[3] - box[1]))


def frame_distances(frames: np.ndarray) -> np.ndarray:
    """Mean premultiplied RGBA change (0..1) between every two frames, per pixel of the median figure."""
    flat = premultiply(frames).reshape(len(frames), -1) / 255.0
    area = max(1.0, float(np.median((frames[..., 3] >= SOLID).sum((1, 2)))))
    out = np.zeros((len(frames), len(frames)))
    for i in range(len(frames)):
        for j in range(i):
            out[i, j] = out[j, i] = float(np.abs(flat[i] - flat[j]).sum() / 4 / area)
    return out


def rank_seams(distance: np.ndarray, shortest: int = 3, top: int = 5) -> list[dict[str, Any]]:
    """Loop windows [start, end) by how the jump from their last frame back to their first compares with
    an ordinary step; 1.0 is a join that looks like any other step."""
    n = len(distance)
    step = float(np.median([distance[i, i + 1] for i in range(n - 1)])) if n > 1 else 0.0
    seams = [{"start": s, "end": e, "cost": round(float(distance[e - 1, s] / max(step, 1e-9)), 4)}
             for s in range(n) for e in range(s + shortest, n + 1)]
    return sorted(seams, key=lambda seam: (abs(seam["cost"] - 1), seam["start"] - seam["end"]))[:top]


def frame_checks(frames: np.ndarray, *, cycle: bool = False, allow_duplicates: bool = False
                 ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Checks on the frames of one action, and the numbers behind them."""
    ratios = [head_ratio(frame) for frame in frames]
    known = [ratio for ratio in ratios if ratio is not None]
    checks = [check("no-blank-frame", len(known) == len(ratios), ratios.count(None), 0)]
    middle = float(np.median(known)) if known else 0.0
    worst = max((abs(ratio / middle - 1) for ratio in known), default=0.0) if middle else 0.0
    checks.append(check("head-ratio", worst <= HEAD_TOLERANCE, round(worst, 3), HEAD_TOLERANCE))
    distance = frame_distances(frames)
    pairs = [[i, j] for i in range(len(frames)) for j in range(i + 1, len(frames)) if distance[i, j] < DUPLICATE]
    if not allow_duplicates:
        checks.append(check("near-duplicates", not pairs, pairs[:8], []))
    if cycle and len(frames) > 2:
        step = float(np.median([distance[i, i + 1] for i in range(len(frames) - 1)]))
        wrap = float(distance[-1, 0] / max(step, 1e-9))
        checks.append(check("loop-join", wrap <= WRAP_MAX, round(wrap, 3), WRAP_MAX))
    return checks, {"headRatios": [None if r is None else round(r, 4) for r in ratios], "duplicates": pairs,
                    "seams": rank_seams(distance)}
