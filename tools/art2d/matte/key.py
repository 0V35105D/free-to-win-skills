"""Known-key matting: C = a * F + (1 - a) * K with K known, so the subject colour F can be solved.

``hard`` keeps binary alpha (pixel art), ``soft`` solves partial alpha on edges. Both work for any
magenta, green or blue key.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from ..core.colour import nearest, parse_hex, to_hex
from ..core.io import InputError
from ..core.publish import check
from ..core.regions import border_connected, dilate, label

NAMED_KEYS = {"magenta": (255, 0, 255), "green": (0, 255, 0), "blue": (0, 0, 255)}
RING = 4                 # px of border read to measure the key
RING_SHARE = 0.6         # share of the ring that must be key colour
RING_NEAR = 90.0         # RGB distance from the declared key that still counts as key
BACKGROUND = 28.0        # RGB distance to the key that is always background (soft)
SUBJECT = 150.0          # RGB distance from which a pixel can be a pure subject colour
EDGE = 3                 # px of the edge where alpha may be partial
REACH = 4                # px searched for a pure subject colour
SPILL_REACH = 8          # px around an edge pixel whose clean interior shows the subject's own hue
_YCC = np.array([[0.299, 0.587, 0.114], [-0.168736, -0.331264, 0.5], [0.5, -0.418688, -0.081312]], np.float32)


@dataclass(frozen=True)
class Key:
    rgb: tuple[float, float, float]
    high: tuple[int, ...]  # the channels the key is strong in
    low: tuple[int, ...]

    @classmethod
    def of(cls, rgb: Sequence[float]) -> "Key":
        """Magenta, green or blue family, by whichever leans furthest."""
        families = [((0, 2), (1,)), ((1,), (0, 2)), ((2,), (0, 1))]
        lean, high, low = max((min(rgb[c] for c in high) - max(rgb[c] for c in low), high, low)
                              for high, low in families)
        if lean < 60:
            raise InputError(f"key {to_hex(rgb)} is not a clear magenta, green or blue")
        return cls(tuple(float(v) for v in rgb), high, low)

    def dominance(self, rgb: np.ndarray) -> np.ndarray:
        """How far a colour leans to the key: min of its strong channels less max of the others."""
        return rgb[..., self.high].min(-1) - rgb[..., self.low].max(-1)

    def distance(self, rgb: np.ndarray) -> np.ndarray:
        return np.sqrt(((rgb - np.array(self.rgb, np.float32)) ** 2).sum(-1))


def estimate_key(rgba: np.ndarray, declared: str = "auto") -> Key:
    """The backdrop colour measured on the border; ``#rrggbb`` is used as given."""
    if declared.startswith("#"):
        return Key.of(parse_hex(declared))
    if declared != "auto" and declared not in NAMED_KEYS:
        raise InputError(f"key must be auto, {', '.join(NAMED_KEYS)} or #rrggbb")
    ring = np.ones(rgba.shape[:2], bool)
    ring[RING:-RING, RING:-RING] = False
    colours = rgba[ring & (rgba[..., 3] > 250)][:, :3].astype(np.float32)
    if len(colours) < ring.sum() / 2:
        raise InputError("the border is transparent; there is no key backdrop to remove")
    if declared == "auto":
        near = np.stack([np.sqrt(((colours - key) ** 2).sum(-1)) for key in NAMED_KEYS.values()])
        declared = list(NAMED_KEYS)[int((near < RING_NEAR).sum(1).argmax())]
    distance = np.sqrt(((colours - NAMED_KEYS[declared]) ** 2).sum(-1))
    share = float((distance < RING_NEAR).mean())
    if share < RING_SHARE:
        raise InputError(f"only {share:.0%} of the border is a {declared} key; pass --key #rrggbb")
    return Key.of(np.median(colours[distance < RING_NEAR], axis=0))


def protect_mask(rgba: np.ndarray, colours: Sequence[str], tolerance: float = 0.03) -> np.ndarray:
    """Pixels within OKLab ``tolerance`` of a listed design colour; they are never keyed or despilled."""
    if not colours:
        return np.zeros(rgba.shape[:2], bool)
    _, distance = nearest(rgba[..., :3].reshape(-1, 3), [parse_hex(c) for c in colours])
    return (distance <= tolerance).reshape(rgba.shape[:2])


def unmix(rgb: np.ndarray, alpha: np.ndarray, key: Key) -> np.ndarray:
    """F = (C - (1 - a) K) / a, clipped to 0..255; 0 where alpha is 0."""
    a = alpha[..., None]
    solved = (rgb - (1 - a) * np.array(key.rgb, np.float32)) / np.maximum(a, 1e-6)
    return np.where(a > 0, np.clip(solved, 0, 255), 0)


def _box_sum(plane: np.ndarray, radius: int) -> np.ndarray:
    size = 2 * radius + 1
    total = np.pad(np.pad(plane, radius), ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)
    return total[size:, size:] - total[:-size, size:] - total[size:, :-size] + total[:-size, :-size]


def despill(rgb: np.ndarray, where: np.ndarray, deep: np.ndarray, key: Key, slack: float = 12.0) -> np.ndarray:
    """Take key excess out of the key's strong channels, down to what the clean interior (``deep``) nearby
    shows plus ``slack``; a subject that owns the key's hue keeps it."""
    out = rgb.copy()
    excess = key.dominance(rgb)
    own = _box_sum(np.where(deep, np.maximum(excess, 0), 0), SPILL_REACH) / np.maximum(_box_sum(deep, SPILL_REACH), 1)
    excess = excess - own
    spill = where & (excess > slack)
    for channel in key.high:
        out[..., channel][spill] -= excess[spill]
    return np.clip(out, 0, 255)


def _background(near: np.ndarray, keep_enclosed: bool, protect: np.ndarray) -> np.ndarray:
    near = near & ~protect
    return border_connected(near) if keep_enclosed else near


def hard_alpha(rgb: np.ndarray, key: Key, protect: np.ndarray, keep_enclosed: bool,
               threshold: float = 100.0, edge: float = 150.0) -> np.ndarray:
    """Binary alpha: the key goes, then key-tinted pixels touching it."""
    distance = key.distance(rgb)
    background = _background(distance <= threshold, keep_enclosed, protect)
    tinted = (distance <= edge) & (key.dominance(rgb) >= 0.5 * key.dominance(np.array(key.rgb))) & ~protect
    background |= tinted & dilate(background, 1)
    return (~background).astype(np.float32)


def soft_alpha(rgb: np.ndarray, key: Key, protect: np.ndarray, keep_enclosed: bool) -> np.ndarray:
    """Alpha solved on a narrow edge band against purer subject colours further in.

    Stepping inward alpha never falls: a pixel is at least as opaque as its most opaque neighbour
    on the outer side.
    """
    space = _YCC.T
    offset = (rgb - np.array(key.rgb, np.float32)) @ space
    distance = np.sqrt((offset ** 2).sum(-1))
    background = _background(key.distance(rgb) <= BACKGROUND, keep_enclosed, protect)
    depth = np.full(rgb.shape[:2], EDGE + REACH + 1, np.int32)
    depth[background] = 0
    grown = background
    for step in range(1, EDGE + REACH + 1):
        wider = dilate(grown, 1)
        depth[wider & ~grown] = step
        grown = wider
    near = np.sqrt((offset ** 2).sum(-1)) < SUBJECT * 0.5
    open_key = near & (key.dominance(rgb) >= 0.6 * key.dominance(np.array(key.rgb)))
    if keep_enclosed:
        open_key &= grown
    zone = ~background & ~protect & ((depth <= EDGE) | open_key)
    alpha = (~background).astype(np.float32)
    ys, xs = np.nonzero(zone)
    if len(ys) == 0:
        return alpha
    h, w = background.shape
    here, depth_here = offset[ys, xs], depth[ys, xs]
    weight, total = np.zeros(len(ys), np.float32), np.zeros(len(ys), np.float32)
    for dy in range(-REACH, REACH + 1):
        for dx in range(-REACH, REACH + 1):
            if dx * dx + dy * dy > REACH * REACH or not (dx or dy):
                continue
            yy, xx = np.clip(ys + dy, 0, h - 1), np.clip(xs + dx, 0, w - 1)
            pure = offset[yy, xx]
            length2 = np.maximum((pure ** 2).sum(-1), 1e-3)
            a = (here * pure).sum(-1) / length2
            miss = np.sqrt(((here - a[:, None] * pure) ** 2).sum(-1))
            usable = (depth[yy, xx] > depth_here) & (distance[yy, xx] >= SUBJECT * 0.4) & (a > 0) & (a <= 1.02) \
                & (miss <= 10 + 0.12 * distance[ys, xs])
            # prefer the purest candidate: it explains the pixel with the smallest alpha
            share = np.where(usable, np.exp(-np.clip(a, 0, 2) / 0.06), 0)
            weight += share
            total += share * a
    solved = np.where(weight > 0, total / np.maximum(weight, 1e-30), distance[ys, xs] >= SUBJECT * 0.5)
    solved = np.where(solved < 0.04, 0, np.where(solved > 0.96, 1, solved))
    alpha[ys, xs] = np.clip(solved, 0, 1)
    for step in range(2, EDGE + 1):
        outer = np.where(depth == step - 1, alpha, 0)
        p = np.pad(outer, 1)
        best = np.max([p[1 + i:h + 1 + i, 1 + j:w + 1 + j] for i in (-1, 0, 1) for j in (-1, 0, 1)], axis=0)
        level = zone & (depth == step)
        alpha[level] = np.maximum(alpha[level], best[level])
    return alpha


def matte(rgba: np.ndarray, *, key: str = "auto", quality: str = "auto", sampling: str = "linear",
          protect: Sequence[str] = (), keep_enclosed: bool = False) -> tuple[np.ndarray, list[dict[str, Any]], dict]:
    """Remove a flat key backdrop. ``auto`` is hard for nearest (pixel art) and soft otherwise, for every key."""
    if quality not in ("auto", "hard", "soft") or sampling not in ("nearest", "linear"):
        raise InputError("quality is auto, hard or soft; sampling is nearest or linear")
    resolved = quality if quality != "auto" else ("hard" if sampling == "nearest" else "soft")
    found = estimate_key(rgba, key)
    rgb = rgba[..., :3].astype(np.float32)
    guard = protect_mask(rgba, protect)
    if resolved == "hard":
        alpha, colour = hard_alpha(rgb, found, guard, keep_enclosed), rgb
    else:
        alpha = soft_alpha(rgb, found, guard, keep_enclosed)
        colour = np.where((alpha < 1)[..., None], unmix(rgb, alpha, found), rgb)
        edge = dilate(alpha < 1, EDGE)
        colour = despill(colour, edge & (alpha > 0) & ~guard, ~edge, found)
    native = rgba[..., 3] / 255.0
    alpha = np.minimum(alpha, native >= 0.5 if resolved == "hard" else native)
    out = np.concatenate([colour, alpha[..., None] * 255], -1)
    out = np.clip(np.floor(out + 0.5), 0, 255).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    visible = out[..., 3] > 0
    left = visible & (found.distance(out[..., :3].astype(np.float32)) < BACKGROUND) & ~guard
    if keep_enclosed:
        left &= dilate(~visible, 1)
    ring = np.ones(visible.shape, bool)
    ring[1:-1, 1:-1] = False
    checks = [check("subject-remains", bool(visible.any()), int(visible.sum()), "> 0"),
              check("no-key-left", not left.any(), int(left.sum()), 0),
              check("border-is-clear", float(visible[ring].mean()) <= 0.02, round(float(visible[ring].mean()), 4), 0.02)]
    return out, checks, {"key": to_hex(found.rgb), "quality": resolved, "parts": label(visible)[1]}
