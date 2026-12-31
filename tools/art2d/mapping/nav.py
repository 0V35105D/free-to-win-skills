"""Can the player get there? A navigation grid with an exact thin-gap test and a reachability proof.

Rules (kept in the numbering of the upstream rule book):
 N1  World pixels, y down.
 N2  The actor is an ellipse rx = r, ry = r * ySquash; its 9 samples are the centre and 8 rim points.
 N3  Without walk regions the walk area is the closed world box; with them, inside a region and in none
     of its holes (even-odd).
 N4  Blockers: solids, rects, solid object footprints, tile collision and blocking material pixels.
 N5  Solids are closed: a point on the boundary is blocked.
 N6  Footprints scale once with their object, mirror with flipX and are never inflated by the actor.
 N7  Placed tiles block with their own shapes, or the whole cell when walkable is false without shapes.
 N8  Material pixels cover half-open squares; solid blocks, liquid and hazard block unless walkable.
 N9  A position is valid when all 9 samples are in the walk area and off every blocker.
 N10 A straight move is clear when samples at most half a cell apart are valid and the centre's exact path
     crosses no blocker, so a wall thinner than the sample spacing is never jumped.
 N11 one_way material blocks only moves with a downward part that enter it from other material.
 N12 cell = max(1, round(r / 2)); nodes sit at cell centres.
 N13 Moves join 4-neighbours whose straight move is clear.
 N14 A point joins the grid at valid nodes within two cells that it reaches in a clear straight move.
     Targets need a reached joined node; with ``reach``, any reached node that near; portals need a
     reached node on (crossing) or within ``radius`` of (intent) their trigger.
 N15 Latches, intent direction and moving obstacles are the game's business, not modelled here.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from ..core.io import InputError
from ..core.publish import check
from ..core.regions import merge_rects
from .bundle import BLOCK, ONE_WAY, Bundle
from .geometry import Polygon, Shape

E, S, W, N = 1, 2, 4, 8
MAX_NODES = 1 << 22
SLIVER = 1e-9
Point = Sequence[float]


class Collision:
    """Validity (N9) and clear moves (N10, N11) of one actor on one map."""

    def __init__(self, world: tuple[float, float], radius: float, y_squash: float = 1.0,
                 solids: Sequence[Shape] = (), regions: Sequence[Polygon] = (),
                 materials: np.ndarray | None = None, material_scale: int = 1) -> None:
        self.world, self.radius = world, radius
        self.solids, self.regions = list(solids), list(regions)
        self.materials, self.scale = materials, material_scale
        self.cell = max(1, math.floor(radius / 2 + 0.5))
        rx, ry, d = radius, radius * y_squash, math.sqrt(0.5)
        self.offsets = np.array([(0, 0), (rx, 0), (rx * d, ry * d), (0, ry), (-rx * d, ry * d), (-rx, 0),
                                 (-rx * d, -ry * d), (0, -ry), (rx * d, -ry * d)])
        self.bounds = np.array([solid.bounds for solid in self.solids]).reshape(-1, 4)

    @classmethod
    def of(cls, bundle: Bundle) -> "Collision":
        actor = bundle.doc["actor"]
        return cls(bundle.world, actor["radius"], actor.get("ySquash", 1.0), bundle.blockers, bundle.regions,
                   bundle.materials, bundle.material_scale)

    def material(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        """FREE, BLOCK or ONE_WAY at points (N8)."""
        mx, my = np.floor(xs / self.scale).astype(np.int64), np.floor(ys / self.scale).astype(np.int64)
        height, width = self.materials.shape
        inside = (mx >= 0) & (my >= 0) & (mx < width) & (my < height)
        return np.where(inside, self.materials[np.clip(my, 0, height - 1), np.clip(mx, 0, width - 1)], 0)

    def free(self, xs: Any, ys: Any, solids: Sequence[Shape] | None = None) -> np.ndarray:
        """Single points: in the walk area and on no blocker."""
        xs, ys = np.broadcast_arrays(np.asarray(xs, np.float64), np.asarray(ys, np.float64))
        if self.regions:
            ok = np.zeros(xs.shape, bool)
            for region in self.regions:
                ok |= region.contains(xs, ys)
        else:
            ok = (xs >= 0) & (xs <= self.world[0]) & (ys >= 0) & (ys <= self.world[1])
        for solid in self.solids if solids is None else solids:
            ok &= ~solid.contains(xs, ys)
        if self.materials is not None:
            ok &= self.material(xs, ys) != BLOCK
        return ok

    def _free_grid(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        """free() on ascending xs by ys, testing every solid only inside its bounds."""
        ok = self.free(xs[None, :], ys[:, None], ())
        for solid, (x0, y0, x1, y1) in zip(self.solids, self.bounds):
            i0, i1 = np.searchsorted(xs, x0, "left"), np.searchsorted(xs, x1, "right")
            j0, j1 = np.searchsorted(ys, y0, "left"), np.searchsorted(ys, y1, "right")
            if i0 < i1 and j0 < j1:
                ok[j0:j1, i0:i1] &= ~solid.contains(xs[None, i0:i1], ys[j0:j1, None])
        return ok

    def valid_grid(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        ok = np.ones((len(ys), len(xs)), bool)
        for ox, oy in self.offsets:
            ok &= self._free_grid(xs + ox, ys + oy)
        return ok

    def valid(self, point: Point) -> bool:
        return self.clear(point, point)

    def clear(self, a: Point, b: Point) -> bool:
        """Can the actor move straight from a to b (N10, N11)?"""
        (ax, ay), (bx, by) = a, b
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        reach = np.abs(self.offsets).max(0)
        low = np.minimum((ax, ay), (bx, by)) - reach
        high = np.maximum((ax, ay), (bx, by)) + reach
        near = (self.bounds[:, 0] <= high[0]) & (self.bounds[:, 2] >= low[0]) \
            & (self.bounds[:, 1] <= high[1]) & (self.bounds[:, 3] >= low[1])
        solids = [self.solids[i] for i in np.flatnonzero(near)]
        steps = max(1, math.ceil(length / (self.cell / 2)))
        t = np.arange(steps + 1) / steps
        xs, ys = ax + dx * t, ay + dy * t
        sx, sy = xs[:, None] + self.offsets[:, 0], ys[:, None] + self.offsets[:, 1]
        if not self.free(sx, sy, solids).all():
            return False
        if length == 0:
            return True
        down = dy > 0 and self.materials is not None
        if down:
            on = self.material(sx, sy) == ONE_WAY
            if (on[1:] & ~on[:-1]).any():
                return False
        cuts = [0.0, 1.0]
        for part in [*solids, *self.regions]:
            cuts += part.breaks(ax, ay, dx, dy)
        if self.materials is not None:
            for start, step in ((ax, dx), (ay, dy)):
                if step:
                    ends = sorted((start / self.scale, (start + step) / self.scale))
                    lines = np.arange(math.ceil(ends[0]), math.floor(ends[1]) + 1) * self.scale
                    cuts += ((lines - start) / step).tolist()
        cut = np.unique(np.clip(cuts, 0, 1))
        middle = ((cut[:-1] + cut[1:]) / 2)[(cut[1:] - cut[:-1]) * length > SLIVER]
        mx, my = ax + dx * middle, ay + dy * middle
        if not self.free(mx, my, solids).all():
            return False
        if down:
            path = self.material(np.array([ax, *mx, bx]), np.array([ay, *my, by])) == ONE_WAY
            return not (path[1:] & ~path[:-1]).any()
        return True


def _suspects(model: Collision, lines: np.ndarray, starts: np.ndarray, axis: int) -> np.ndarray:
    """Grid edges a boundary may cross, shape (len(lines), len(starts)); a superset is fine because each
    one is then tested exactly. ``axis`` 0: edges run along x on y = line; 1: along y on x = line."""
    out = np.zeros((len(lines), len(starts)), bool)
    parts = [*model.solids, *model.regions]
    first = starts[0]
    for part in parts:
        low, high = part.bounds[1 - axis], part.bounds[3 - axis]
        for row in range(int(np.searchsorted(lines, low, "left")), int(np.searchsorted(lines, high, "right"))):
            line = float(lines[row])
            origin, step = ((0.0, line), (1.0, 0.0)) if axis == 0 else ((line, 0.0), (0.0, 1.0))
            for at in part.breaks(*origin, *step):
                index = math.floor((at - first) / model.cell)
                out[row, max(0, index - 1):max(0, index + 2)] = True
    if model.materials is not None:
        filled = np.pad(np.cumsum(np.cumsum(model.materials > 0, 0, dtype=np.int64), 1), ((1, 0), (1, 0)))
        if axis == 1:
            filled = filled.T
        reach = np.abs(model.offsets).max(0)
        wide, deep = filled.shape[1] - 1, filled.shape[0] - 1

        def span(low: np.ndarray, high: np.ndarray, size: int) -> tuple[np.ndarray, np.ndarray]:
            return (np.clip(np.floor(low / model.scale).astype(int), 0, size),
                    np.clip(np.floor(high / model.scale).astype(int) + 1, 0, size))

        r0, r1 = span(lines - reach[1 - axis], lines + reach[1 - axis], deep)
        c0, c1 = span(starts - reach[axis], starts + model.cell + reach[axis], wide)
        out |= (filled[np.ix_(r1, c1)] - filled[np.ix_(r0, c1)] - filled[np.ix_(r1, c0)] + filled[np.ix_(r0, c0)]) > 0
    return out


@dataclass
class Grid:
    model: Collision
    valid: np.ndarray
    moves: np.ndarray  # E, S, W, N bits per node

    def point(self, node: tuple[int, int]) -> tuple[float, float]:
        return (node[1] + 0.5) * self.model.cell, (node[0] + 0.5) * self.model.cell


def build_grid(model: Collision) -> Grid:
    cell = model.cell
    cols, rows = (max(1, math.ceil(side / cell)) for side in model.world)
    if cols * rows > MAX_NODES:
        raise InputError(f"a {cols}x{rows} navigation grid is too large; split the map")
    xs, ys = (np.arange(cols) + 0.5) * cell, (np.arange(rows) + 0.5) * cell
    valid = model.valid_grid(xs, ys)
    moves = np.zeros(valid.shape, np.uint8)
    if cols > 1:
        open_x = valid[:, :-1] & valid[:, 1:] & model.valid_grid(xs[:-1] + cell / 2, ys)
        for row, col in np.argwhere(open_x & _suspects(model, ys, xs[:-1], 0)).tolist():
            open_x[row, col] = model.clear((xs[col], ys[row]), (xs[col + 1], ys[row]))
        moves[:, :-1] |= open_x * np.uint8(E)
        moves[:, 1:] |= open_x * np.uint8(W)
    if rows > 1:
        down = valid[:-1] & valid[1:] & model.valid_grid(xs, ys[:-1] + cell / 2)
        up = down.copy()
        for row, col in np.argwhere(down & _suspects(model, xs, ys[:-1], 1).T).tolist():
            top, bottom = (xs[col], ys[row]), (xs[col], ys[row + 1])
            down[row, col], up[row, col] = model.clear(top, bottom), model.clear(bottom, top)
        moves[:-1] |= down * np.uint8(S)
        moves[1:] |= up * np.uint8(N)
    return Grid(model, valid, moves)


def join(grid: Grid, point: Point) -> list[tuple[int, int]]:
    """The nodes a point joins (N14), nearest first."""
    if not grid.model.valid(point):
        return []
    rows, cols = grid.valid.shape
    row, col = (min(size - 1, max(0, int(v // grid.model.cell))) for v, size in ((point[1], rows), (point[0], cols)))
    near = []
    for r in range(max(0, row - 2), min(rows, row + 3)):
        for c in range(max(0, col - 2), min(cols, col + 3)):
            if grid.valid[r, c]:
                x, y = grid.point((r, c))
                near.append(((x - point[0]) ** 2 + (y - point[1]) ** 2, r, c))
    return [(r, c) for _, r, c in sorted(near) if grid.model.clear(point, grid.point((r, c)))]


def flood(grid: Grid, starts: list[tuple[int, int]]) -> np.ndarray:
    """Moves from the nearest start to every node, -1 when unreachable (N13)."""
    distance = np.full(grid.valid.shape, -1, np.int64)
    queue = deque()
    for node in starts:
        if distance[node] < 0:
            distance[node] = 0
            queue.append(node)
    while queue:
        row, col = queue.popleft()
        bits, step = int(grid.moves[row, col]), distance[row, col] + 1
        for bit, r, c in ((E, row, col + 1), (S, row + 1, col), (W, row, col - 1), (N, row - 1, col)):
            if bits & bit and distance[r, c] < 0:
                distance[r, c] = step
                queue.append((r, c))
    return distance


def _portal_steps(grid: Grid, distance: np.ndarray, portal: dict[str, Any]) -> int | None:
    trigger = portal["trigger"]
    rows, cols = distance.shape
    xs, ys = (np.arange(cols) + 0.5) * grid.model.cell, ((np.arange(rows) + 0.5) * grid.model.cell)[:, None]
    if trigger["shape"] == "rect":
        x0, y0, x1, y1 = trigger["x"], trigger["y"], trigger["x"] + trigger["w"], trigger["y"] + trigger["h"]
        away = np.hypot(np.maximum(np.maximum(x0 - xs, xs - x1), 0), np.maximum(np.maximum(y0 - ys, ys - y1), 0))
    else:
        away = np.maximum(np.hypot(xs - trigger["cx"], ys - trigger["cy"]) - trigger["r"], 0)
    limit = portal.get("radius", 0) if portal.get("activation", "crossing") == "intent" else 0
    hits = distance[(distance >= 0) & (away <= limit)]
    if len(hits):
        return int(hits.min())
    if portal.get("activation", "crossing") == "intent":
        return None
    near = np.argwhere((distance >= 0) & (away <= 2 * grid.model.cell))
    for row, col in sorted(near.tolist(), key=lambda node: (away[node[0], node[1]], node)):
        x, y = grid.point((row, col))
        if trigger["shape"] == "rect":
            to = (min(max(x, x0), x1), min(max(y, y0), y1))
        else:
            part = trigger["r"] / max(math.hypot(x - trigger["cx"], y - trigger["cy"]), 1e-9)
            to = (trigger["cx"] + (x - trigger["cx"]) * part, trigger["cy"] + (y - trigger["cy"]) * part)
        if grid.model.clear((x, y), to):
            return int(distance[row, col]) + 1
    return None


def prove(bundle: Bundle) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The nav_grid.v1 document of a map and one check per spawn, target and portal."""
    model = Collision.of(bundle)
    grid = build_grid(model)
    starts: list[tuple[int, int]] = []
    results = []
    spawns = bundle.doc.get("spawns", [])
    if not spawns:
        raise InputError("a reachability proof needs at least one spawn")

    def note(kind: str, ident: str, steps: int | None, reason: str) -> None:
        results.append({"kind": kind, "id": ident, "reachable": steps is not None, "steps": steps,
                        "reason": None if steps is not None else reason})

    for spawn in spawns:
        nodes = join(grid, (spawn["x"], spawn["y"]))
        starts += nodes
        note("spawn", spawn["id"], 0 if nodes else None, "the actor does not fit here")
    distance = flood(grid, starts)
    for target in bundle.doc.get("targets", []):
        point = (target["x"], target["y"])
        if "reach" in target:
            rows, cols = np.nonzero(distance >= 0)
            gap = ((cols + 0.5) * model.cell - point[0]) ** 2 + ((rows + 0.5) * model.cell - point[1]) ** 2
            steps = distance[rows, cols][gap <= target["reach"] ** 2]
            note("target", target["id"], int(steps.min()) if len(steps) else None, "no reached position is within reach")
            continue
        nodes = join(grid, point)
        steps = [int(distance[node]) for node in nodes if distance[node] >= 0]
        note("target", target["id"], min(steps) if steps else None,
             "no path from any spawn" if nodes else "the actor does not fit here")
    for portal in bundle.doc.get("portals", []):
        note("portal", portal["id"], _portal_steps(grid, distance, portal), "no path to its trigger")
    lost = [f"{item['kind']} {item['id']}: {item['reason']}" for item in results if not item["reachable"]]
    checks = [check("all-reachable", not lost, lost, [])]
    actor = bundle.doc["actor"]
    digits = np.array(list("0123456789abcdef"))[grid.moves]
    digits[~grid.valid] = "#"
    doc = {"schema": "art2d.nav_grid.v1", "map": bundle.doc["id"], "mapSha256": bundle.sha256,
           "world": list(bundle.world), "actor": {"radius": actor["radius"], "ySquash": actor.get("ySquash", 1.0)},
           "cell": model.cell, "cols": grid.valid.shape[1], "rows": grid.valid.shape[0],
           "moves": ["".join(row) for row in digits.tolist()],
           "reachable": ["".join("1" if d >= 0 else "0" for d in row) for row in distance.tolist()],
           "blockedRects": [[v * model.cell for v in rect] for rect in merge_rects(~grid.valid)],
           "targets": results}
    return doc, checks
