"""Procedural effect frames as palette-index grids: burst, ring and slash."""
from __future__ import annotations

import math
import random

import numpy as np

from .raster import centres, line


def _ramp_at(ramp: list[int], t: float) -> int:
    return ramp[min(len(ramp) - 1, int(t * len(ramp)))]


def fx_frames(size: tuple[int, int], *, kind: str, frames: int, radius: float, ramp: list[int],
              center: tuple[float, float], count: int = 10, seed: int = 1, angle: float = 0.0) -> list[np.ndarray]:
    """Every frame has visible pixels; the same arguments always give the same frames."""
    xs, ys = centres(size)
    dx, dy = xs - center[0], ys - center[1]
    distance = np.hypot(dx, dy)
    rng = random.Random(seed)
    rays = [(2 * math.pi * (i + rng.random() * 0.7) / count, 0.6 + 0.4 * rng.random()) for i in range(count)]
    out = []
    for index in range(frames):
        t = index / (frames - 1)
        grid = np.zeros((size[1], size[0]), np.int16)
        colour = _ramp_at(ramp, t * 0.999)
        if kind == "ring":
            outer = radius * (0.35 + 0.65 * math.sqrt(t))
            thick = max(1.0, radius * 0.45 * (1 - t))
            grid[(distance <= outer) & (distance > outer - thick)] = colour
        elif kind == "burst":
            for heading, reach in rays:
                head = max(1.0, radius * reach * math.sqrt(t))
                tail = head * min(0.9, 0.2 + 0.7 * t)
                points = [(center[0] + math.cos(heading) * r, center[1] + math.sin(heading) * r) for r in (tail, head)]
                grid[line(size, points, 1 + (1 - t))] = colour
            if t < 0.5:
                grid[distance <= radius * (0.5 - t) * 0.9] = ramp[0]
        else:  # slash: a crescent that sweeps 200 degrees and thins out
            sweep = np.degrees(np.arctan2(dy, dx)) - angle
            position = ((sweep + 100) % 360) / 200
            head = 0.25 + 0.85 * t
            length = 0.75 * (1 - 0.5 * t)
            along = (position - (head - length)) / length
            thick = radius * 0.4 * np.clip(along, 0, 1) * (1 - 0.6 * t) + 0.8
            arc = (position <= min(1.0, head)) & (along >= 0) & (distance <= radius) & (distance >= radius - thick)
            grid[arc] = colour
            grid[arc & (distance >= radius - thick * 0.4)] = ramp[0]
        out.append(grid)
    return out
