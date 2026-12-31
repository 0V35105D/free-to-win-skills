"""Prove that an edit stayed where it was allowed: all four channels are compared.

Comparing colour alone misses a change between opaque black and transparent, because both
premultiply to 0; alpha is therefore a compared channel in every mode.
"""
from __future__ import annotations

from typing import Any, Sequence

import numpy as np

from ..core.io import InputError
from ..core.publish import check
from ..core.resample import premultiply

Box = Sequence[int]  # half-open x0, y0, x1, y1


def _mask(shape: tuple[int, int], boxes: Sequence[Box], margin: int = 0) -> np.ndarray:
    mask = np.zeros(shape, bool)
    for x0, y0, x1, y1 in boxes:
        if not (0 <= x0 < x1 <= shape[1] and 0 <= y0 < y1 <= shape[0]):
            raise InputError(f"box {x0},{y0},{x1},{y1} is not inside the {shape[1]}x{shape[0]} image")
        mask[max(0, y0 - margin):y1 + margin, max(0, x0 - margin):x1 + margin] = True
    return mask


def _blur(pixels: np.ndarray) -> np.ndarray:
    p = np.pad(pixels, ((1, 1), (1, 1), (0, 0)), "edge")
    rows = p[:-2] + p[1:-1] + p[2:]
    return (rows[:, :-2] + rows[:, 1:-1] + rows[:, 2:]) / 9


def changed_pixels(before: np.ndarray, after: np.ndarray, *, exact: bool = False,
                   threshold: float = 12.0) -> np.ndarray:
    """Pixels whose RGBA differs. ``exact``: any byte; else any 3x3-blurred premultiplied channel moved
    by more than ``threshold`` levels."""
    if before.shape != after.shape:
        raise InputError("the images have different sizes; an edit check needs the same canvas")
    if exact:
        return (before != after).any(-1)
    return (np.abs(_blur(premultiply(before)) - _blur(premultiply(after))) > threshold).any(-1)


def edit_locality(before: np.ndarray, after: np.ndarray, *, edit: Sequence[Box] = (), protect: Sequence[Box] = (),
                  exact: bool = False, threshold: float = 12.0, margin: int = 1
                  ) -> tuple[list[dict[str, Any]], np.ndarray]:
    """Checks and the changed-pixel mask. Outside ``edit`` (plus ``margin`` when not exact) and inside
    ``protect`` nothing may change."""
    if not edit and not protect:
        raise InputError("nothing to check: give --edit-box or --protect-box")
    changed = changed_pixels(before, after, exact=exact, threshold=threshold)
    checks = []
    if protect:
        hits = int((changed & _mask(changed.shape, protect)).sum())
        checks.append(check("protected-unchanged", hits == 0, hits, 0))
    if edit:
        spill = int((changed & ~_mask(changed.shape, edit, 0 if exact else margin)).sum())
        checks.append(check("outside-edit-unchanged", spill == 0, spill, 0))
        inside = int((changed & _mask(changed.shape, edit)).sum())
        checks.append(check("edit-is-visible", inside > 0, inside, "> 0"))
    return checks, changed


def diff_image(after: np.ndarray, changed: np.ndarray) -> np.ndarray:
    """The edited image dimmed to grey with changed pixels in red."""
    grey = (premultiply(after)[..., :3] @ np.array([0.2126, 0.7152, 0.0722]) * 0.5).astype(np.uint8)
    out = np.dstack([grey, grey, grey, np.full(grey.shape, 255, np.uint8)])
    out[changed] = (255, 40, 40, 255)
    return out
