"""Hard-edged drawing on a grid of palette indices (0 is transparent)."""
from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

from ..core.io import InputError


def centres(size: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    """Pixel-centre coordinates (x, y) of a (width, height) canvas."""
    return np.meshgrid(np.arange(size[0]) + 0.5, np.arange(size[1]) + 0.5)


def ellipse(size: tuple[int, int], box: Sequence[float]) -> np.ndarray:
    x, y, w, h = box
    if w <= 0 or h <= 0:
        return np.zeros((size[1], size[0]), bool)
    xs, ys = centres(size)
    return ((xs - x - w / 2) / (w / 2)) ** 2 + ((ys - y - h / 2) / (h / 2)) ** 2 <= 1


def polygon(size: tuple[int, int], points: Sequence[Sequence[float]]) -> np.ndarray:
    """Even-odd fill sampled at pixel centres."""
    xs, ys = centres(size)
    inside = np.zeros(xs.shape, bool)
    for (ax, ay), (bx, by) in zip(points, [points[-1], *points[:-1]]):
        if ay != by:
            inside ^= ((ay > ys) != (by > ys)) & (xs < (bx - ax) * (ys - ay) / (by - ay) + ax)
    return inside


def line(size: tuple[int, int], points: Sequence[Sequence[float]], width: float) -> np.ndarray:
    """A polyline of round-capped segments ``width`` pixels thick."""
    xs, ys = centres(size)
    mask = np.zeros(xs.shape, bool)
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        dx, dy = bx - ax, by - ay
        length2 = dx * dx + dy * dy
        t = np.clip(((xs - ax) * dx + (ys - ay) * dy) / length2, 0, 1) if length2 else np.zeros(xs.shape)
        # 0.71 keeps a 1 px diagonal unbroken
        mask |= (xs - ax - t * dx) ** 2 + (ys - ay - t * dy) ** 2 <= max(width / 2, 0.71) ** 2
    return mask


def shape_mask(size: tuple[int, int], shape: dict[str, Any], offset: tuple[int, int]) -> np.ndarray:
    dx, dy = offset
    kind = shape["kind"]
    if kind in ("rect", "ellipse"):
        x, y, w, h = shape["box"]
        x, y = x + dx, y + dy
        if x < 0 or y < 0 or x + w > size[0] or y + h > size[1]:
            raise InputError(f"{kind} {shape['box']} leaves the canvas")
        if kind == "ellipse":
            return ellipse(size, (x, y, w, h))
        xs, ys = centres(size)
        return (xs >= x) & (xs < x + w) & (ys >= y) & (ys < y + h)
    points = [(px + dx, py + dy) for px, py in shape["points"]]
    if any(not (0 <= px <= size[0] and 0 <= py <= size[1]) for px, py in points):
        raise InputError(f"{kind} leaves the canvas")
    return polygon(size, points) if kind == "polygon" else line(size, points, shape.get("width", 1))


def blit(grid: np.ndarray, cells: np.ndarray, x: int, y: int, what: str) -> None:
    """Paint the non-zero ``cells`` at (x, y); a painted cell outside the canvas is an error."""
    ys, xs = np.nonzero(cells)
    if len(xs) == 0:
        return
    if xs.min() + x < 0 or ys.min() + y < 0 or xs.max() + x >= grid.shape[1] or ys.max() + y >= grid.shape[0]:
        raise InputError(f"{what} leaves the {grid.shape[1]}x{grid.shape[0]} canvas")
    grid[ys + y, xs + x] = cells[ys, xs]


def outline(grid: np.ndarray, fill: int, by_colour: dict[int, int]) -> np.ndarray:
    """A 1 px ring on the 4-neighbours of the art. ``by_colour`` picks a ring colour per touched colour."""
    solid = grid > 0
    if solid[0].any() or solid[-1].any() or solid[:, 0].any() or solid[:, -1].any():
        raise InputError("the outline needs a 1 px empty margin around the art")
    out = grid.copy()
    p = np.pad(grid, 1)
    near = np.stack([p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]])
    ring = ~solid & (near > 0).any(0)
    out[ring] = fill
    for colour, line_colour in by_colour.items():
        out[ring & (near == colour).any(0)] = line_colour
    return out


def two_bone(root: Sequence[float], target: Sequence[float], lengths: Sequence[float],
             bend: int) -> list[tuple[float, float]]:
    """Two-bone IK: root, joint, end. A target out of reach is approached in a straight line."""
    a, b = lengths
    dx, dy = target[0] - root[0], target[1] - root[1]
    distance = min(max(math.hypot(dx, dy), abs(a - b), 1e-6), a + b)
    heading = math.atan2(dy, dx)
    cosine = (a * a + distance * distance - b * b) / (2 * a * distance)
    angle = heading - bend * math.acos(max(-1.0, min(1.0, cosine)))
    joint = (root[0] + a * math.cos(angle), root[1] + a * math.sin(angle))
    return [tuple(root), joint, (root[0] + distance * math.cos(heading), root[1] + distance * math.sin(heading))]


def forward(root: Sequence[float], angles: Sequence[float], lengths: Sequence[float]) -> list[tuple[float, float]]:
    """Two-bone FK. Degrees from straight down, positive forward (+x); the second is relative to the first."""
    points, heading = [tuple(root)], 0.0
    for angle, length in zip(angles, lengths):
        heading += math.radians(angle)
        x, y = points[-1]
        points.append((x + length * math.sin(heading), y + length * math.cos(heading)))
    return points
