"""Closed collision shapes and where a line meets their boundaries (rules N3, N5 and N10)."""
from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

SLACK = 1e-12
Points = Sequence[Sequence[float]]


def in_polygon(xs: np.ndarray, ys: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Even-odd test: left and top edges count as inside, right and bottom as outside."""
    inside = np.zeros(np.broadcast(xs, ys).shape, bool)
    for (ax, ay), (bx, by) in zip(points, np.roll(points, 1, axis=0)):
        if ay != by:
            inside ^= ((ay > ys) != (by > ys)) & (xs < (bx - ax) * (ys - ay) / (by - ay) + ax)
    return inside


class Rect:
    def __init__(self, x: float, y: float, w: float, h: float) -> None:
        self.bounds = (x, y, x + w, y + h)

    def contains(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        x0, y0, x1, y1 = self.bounds
        return (xs >= x0) & (xs <= x1) & (ys >= y0) & (ys <= y1)

    def breaks(self, px: float, py: float, dx: float, dy: float) -> list[float]:
        x0, y0, x1, y1 = self.bounds
        return ([(x - px) / dx for x in (x0, x1)] if dx else []) + ([(y - py) / dy for y in (y0, y1)] if dy else [])

    def polygon(self) -> list[tuple[float, float]]:
        x0, y0, x1, y1 = self.bounds
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


class Ellipse:
    def __init__(self, cx: float, cy: float, rx: float, ry: float, rotate: float = 0) -> None:
        self.cx, self.cy, self.rx, self.ry, self.rotate = cx, cy, rx, ry, rotate
        theta = math.radians(rotate)
        self.cos, self.sin = (math.cos(theta), math.sin(theta)) if rotate else (1.0, 0.0)
        ex = math.hypot(rx * self.cos, ry * self.sin)
        ey = math.hypot(rx * self.sin, ry * self.cos)
        self.bounds = (cx - ex, cy - ey, cx + ex, cy + ey)

    def _unit(self, x: Any, y: Any) -> tuple[Any, Any]:
        return (x * self.cos + y * self.sin) / self.rx, (y * self.cos - x * self.sin) / self.ry

    def contains(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        u, v = self._unit(xs - self.cx, ys - self.cy)
        return u * u + v * v <= 1

    def breaks(self, px: float, py: float, dx: float, dy: float) -> list[float]:
        (u, v), (du, dv) = self._unit(px - self.cx, py - self.cy), self._unit(dx, dy)
        a, b, c = du * du + dv * dv, 2 * (u * du + v * dv), u * u + v * v - 1
        disc = b * b - 4 * a * c
        if abs(disc) <= SLACK * b * b:
            disc = 0.0
        if a == 0 or disc < 0:
            return []
        root = math.sqrt(disc)
        return [(-b - root) / (2 * a), (-b + root) / (2 * a)]

    def polygon(self, sides: int = 24) -> list[tuple[float, float]]:
        turns = [2 * math.pi * i / sides for i in range(sides)]
        ring = [(self.rx * math.cos(t), self.ry * math.sin(t)) for t in turns]
        return [(self.cx + x * self.cos - y * self.sin, self.cy + x * self.sin + y * self.cos) for x, y in ring]


class Polygon:
    """A closed solid, or with ``closed=False`` the even-odd area of a walk region with its holes."""

    def __init__(self, points: Points, holes: Sequence[Points] = (), closed: bool = True) -> None:
        self.points = np.asarray(points, np.float64)
        self.holes = [np.asarray(hole, np.float64) for hole in holes]
        self.closed = closed
        self.bounds = (*self.points.min(0).tolist(), *self.points.max(0).tolist())

    def _edges(self) -> list[tuple[np.ndarray, np.ndarray]]:
        return [edge for ring in (self.points, *self.holes) for edge in zip(ring, np.roll(ring, -1, axis=0))]

    def contains(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        inside = in_polygon(xs, ys, self.points)
        for hole in self.holes:
            inside &= ~in_polygon(xs, ys, hole)
        if self.closed:
            for (ax, ay), (bx, by) in self._edges():
                inside |= (((bx - ax) * (ys - ay) - (by - ay) * (xs - ax) == 0)
                           & (xs >= min(ax, bx)) & (xs <= max(ax, bx)) & (ys >= min(ay, by)) & (ys <= max(ay, by)))
        return inside

    def breaks(self, px: float, py: float, dx: float, dy: float) -> list[float]:
        out = []
        for (ax, ay), (bx, by) in self._edges():
            ex, ey = bx - ax, by - ay
            cross = dx * ey - dy * ex
            if cross:
                t = ((ax - px) * ey - (ay - py) * ex) / cross
                u = ((ax - px) * dy - (ay - py) * dx) / cross
                if -SLACK <= u <= 1 + SLACK:
                    out.append(t)
            elif (ax - px) * dy == (ay - py) * dx:  # collinear: both ends of the overlap
                length2 = dx * dx + dy * dy
                out += [((x - px) * dx + (y - py) * dy) / length2 for x, y in ((ax, ay), (bx, by))]
        return out

    def polygon(self) -> list[tuple[float, float]]:
        return [tuple(point) for point in self.points.tolist()]


Shape = Rect | Ellipse | Polygon


def make_shape(solid: dict[str, Any], dx: float = 0, dy: float = 0) -> Shape | None:
    """A schema shape moved by (dx, dy); None when it has no area and so blocks nothing (N4)."""
    kind = solid["shape"]
    if kind == "rect":
        return Rect(solid["x"] + dx, solid["y"] + dy, solid["w"], solid["h"]) if solid["w"] and solid["h"] else None
    if kind == "ellipse":
        if not (solid["rx"] and solid["ry"]):
            return None
        return Ellipse(solid["cx"] + dx, solid["cy"] + dy, solid["rx"], solid["ry"], solid.get("rotate", 0))
    points = np.asarray(solid["points"], np.float64)
    following = np.roll(points, -1, axis=0)
    if (points[:, 0] * following[:, 1]).sum() - (points[:, 1] * following[:, 0]).sum() == 0:
        return None
    return Polygon(points + (dx, dy))
