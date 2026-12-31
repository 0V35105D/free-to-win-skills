"""PixelSpec: sprites as text. Palette characters, layers, two-bone limbs, frames and clips.

Every pixel is a palette index until the last step, so frames hold only palette colours with
alpha 0 or 255. Drawing outside the canvas is an error, never a crop.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..core.colour import parse_hex
from ..core.io import InputError
from ..core.schema import validate
from . import raster
from .fx import fx_frames

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


@dataclass
class Clip:
    frames: list[int]
    durations: list[int]
    loop: str
    events: list[dict[str, Any]]


@dataclass
class Drawing:
    name: str
    anchor: tuple[float, float]
    frame_names: list[str]
    frames: np.ndarray  # uint8 (n, h, w, 4)
    clips: dict[str, Clip]


class _Painter:
    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec
        self.size = tuple(spec["canvas"])
        for char in spec["palette"]:
            if len(char) != 1 or char in ". ":
                raise InputError(f"palette key {char!r} must be one character other than '.' and space")
        self.index = {char: i + 1 for i, char in enumerate(spec["palette"])}
        self.layers = spec.get("layers", [])
        self.limbs = spec.get("limbs", [])
        names = [part["name"] for part in self.layers + self.limbs]
        if len(set(names)) != len(names):
            raise InputError("layer and limb names must be unique")
        self.ground = float(self.anchor[1])

    @property
    def anchor(self) -> tuple[float, float]:
        return tuple(self.spec.get("anchor", (self.size[0] / 2, self.size[1])))

    def colour(self, char: str) -> int:
        if char not in self.index:
            raise InputError(f"character {char!r} is not in the palette")
        return self.index[char]

    def cells(self, rows: str | list[str]) -> np.ndarray:
        if isinstance(rows, str):
            poses = self.spec.get("poses", {})
            if rows not in poses:
                raise InputError(f"unknown pose {rows!r}")
            rows = poses[rows]
        grid = np.zeros((len(rows), max(1, max(len(row) for row in rows))), np.int16)
        for y, row in enumerate(rows):
            for x, char in enumerate(row):
                if char not in ". ":
                    grid[y, x] = self.colour(char)
        return grid

    def layer(self, grid: np.ndarray, part: dict[str, Any], over: dict[str, Any], dx: int, dy: int) -> None:
        if over.get("hidden", part.get("hidden", False)):
            return
        source = over if ("rows" in over or "shapes" in over) else part
        ox, oy = part.get("origin", (0, 0))
        ox, oy = ox + dx + over.get("dx", 0), oy + dy + over.get("dy", 0)
        if "rows" in source:
            cells = self.cells(source["rows"])
            if over.get("mirror", part.get("mirror", False)):
                cells = cells[:, ::-1]
            raster.blit(grid, cells, ox, oy, f"layer {part['name']!r}")
        elif "shapes" in source:
            for shape in source["shapes"]:
                grid[raster.shape_mask(self.size, shape, (ox, oy))] = self.colour(shape["fill"])
        else:
            raise InputError(f"layer {part['name']!r} has neither rows nor shapes")

    def limb(self, grid: np.ndarray, part: dict[str, Any], pose: dict[str, Any], dx: int, dy: int) -> None:
        root = (part["root"][0] + dx, part["root"][1] + dy)
        if "foot" in pose:
            points = raster.two_bone(root, pose["foot"], part["lengths"], part.get("bend", 1))
        else:
            points = raster.forward(root, pose.get("angles", part.get("angles", (0, 0))), part["lengths"])
        mask = raster.line(self.size, points, part.get("width", 2))
        half = part.get("width", 2) / 2
        if any(not (half <= x <= self.size[0] - half and half <= y <= self.size[1] - half) for x, y in points):
            raise InputError(f"limb {part['name']!r} leaves the canvas")
        grid[mask] = self.colour(part["fill"])

    def frame(self, frame: dict[str, Any]) -> np.ndarray:
        over, poses = frame.get("layers", {}), frame.get("limbs", {})
        known = {part["name"] for part in self.layers}, {part["name"] for part in self.limbs}
        unknown = (over.keys() - known[0]) | (poses.keys() - known[1])
        if unknown:
            raise InputError(f"frame {frame['name']!r} names unknown parts: {', '.join(sorted(unknown))}")
        grid = np.zeros((self.size[1], self.size[0]), np.int16)
        dx, dy = frame.get("dx", 0), frame.get("dy", 0)
        parts = [(part.get("z", 0), i, part) for i, part in enumerate(self.layers + self.limbs)]
        for _, _, part in sorted(parts, key=lambda item: item[:2]):
            if "lengths" in part:
                self.limb(grid, part, poses.get(part["name"], {}), dx, dy)
            else:
                still = part.get("still", False)
                self.layer(grid, part, over.get(part["name"], {}), 0 if still else dx, 0 if still else dy)
        return self.finish(grid[:, ::-1] if frame.get("flipX") else grid, frame["name"])

    def finish(self, grid: np.ndarray, name: str) -> np.ndarray:
        if not grid.any():
            raise InputError(f"frame {name!r} has no visible pixel")
        rule = self.spec.get("outline")
        if rule is None:
            return grid
        by_colour = {self.colour(a): self.colour(b) for a, b in rule.get("map", {}).items()}
        return raster.outline(grid, self.colour(rule["fill"]), by_colour)

    def gait(self, clip: str, *, frames: int, stride: float, lift: float = 2, bob: float = 1,
             swing: float = 25) -> list[dict[str, Any]]:
        """Walk frames: a planted foot slides back at constant speed, then lifts forward."""
        if not any(limb.get("kind", "leg") == "leg" for limb in self.limbs):
            raise InputError(f"clip {clip!r}: a gait needs at least one leg in limbs")
        out = []
        for index in range(frames):
            t = index / frames
            dy = -int(math.floor(bob * (0.5 - 0.5 * math.cos(4 * math.pi * t)) + 0.5))
            limbs = {}
            for limb in self.limbs:
                phase = (t + limb.get("phase", 0)) % 1
                if limb.get("kind", "leg") == "arm":
                    limbs[limb["name"]] = {"angles": (-swing * math.cos(2 * math.pi * phase), swing * 0.6)}
                    continue
                if phase < 0.5:
                    x, y = stride * (0.5 - 2 * phase), 0.0
                else:
                    x, y = stride * (2 * phase - 1.5), lift * math.sin(math.pi * (2 * phase - 1))
                sole = self.ground - limb.get("width", 2) / 2 - ("outline" in self.spec)
                limbs[limb["name"]] = {"foot": (limb["root"][0] + x, sole - y)}
            out.append({"name": f"{clip}-{index}", "dy": dy, "limbs": limbs})
        return out


def _clip(name: str, clip: dict[str, Any], frames: list[int]) -> Clip:
    durations = clip["durationMs"]
    durations = [durations] * len(frames) if isinstance(durations, int) else durations
    if len(durations) != len(frames):
        raise InputError(f"clip {name!r} has {len(frames)} frames and {len(durations)} durations")
    events = clip.get("events", [])
    if any(event["frame"] >= len(frames) for event in events):
        raise InputError(f"clip {name!r} has an event past its last frame")
    return Clip(frames, durations, clip.get("loop", "cycle"), events)


def render(spec: dict[str, Any], variant: str | None = None) -> Drawing:
    """Check and draw a PixelSpec; ``variant`` swaps palette colours, never pixels."""
    validate(spec, "pixelspec.v1")
    painter = _Painter(spec)
    colours = dict(spec["palette"])
    if variant is not None:
        swaps = spec.get("variants", {}).get(variant)
        if swaps is None:
            raise InputError(f"unknown variant {variant!r}")
        if swaps.keys() - colours.keys():
            raise InputError(f"variant {variant!r} names characters that are not in the palette")
        colours.update(swaps)
    for rows in spec.get("poses", {}).values():
        painter.cells(rows)

    names: list[str] = []
    grids: list[np.ndarray] = []

    def add(name: str, grid: np.ndarray) -> int:
        if name in names:
            raise InputError(f"two frames are named {name!r}")
        names.append(name)
        grids.append(grid)
        return len(names) - 1

    declared = spec.get("frames", [])
    clips_in = spec.get("clips", {})
    if declared or not clips_in:
        for frame in declared or [{"name": "still"}]:
            add(frame["name"], painter.frame(frame))
    clips: dict[str, Clip] = {}
    for name, clip in clips_in.items():
        if not _NAME.fullmatch(name):
            raise InputError(f"clip name {name!r} may hold only letters, digits, - and _")
        sources = [key for key in ("frames", "gait", "fx") if key in clip]
        if len(sources) != 1:
            raise InputError(f"clip {name!r} needs exactly one of frames, gait or fx")
        if "frames" in clip:
            missing = [frame for frame in clip["frames"] if frame not in names]
            if missing:
                raise InputError(f"clip {name!r} uses unknown frames: {', '.join(missing)}")
            indices = [names.index(frame) for frame in clip["frames"]]
        elif "gait" in clip:
            indices = [add(frame["name"], painter.frame(frame)) for frame in painter.gait(name, **clip["gait"])]
        else:
            fx = {"center": (painter.size[0] / 2, painter.size[1] / 2), **clip["fx"]}
            fx["ramp"] = [painter.colour(char) for char in fx["ramp"]]
            indices = [add(f"{name}-{i}", painter.finish(grid, f"{name}-{i}"))
                       for i, grid in enumerate(fx_frames(painter.size, **fx))]
        clips[name] = _clip(name, clip, indices)
    if not clips:
        clips["default"] = Clip(list(range(len(names))), [100] * len(names), "once", [])
    table = np.zeros((len(colours) + 1, 4), np.uint8)
    for char, index in painter.index.items():
        table[index] = (*parse_hex(colours[char]), 255)
    return Drawing(spec["name"], painter.anchor, names, table[np.stack(grids)], clips)
