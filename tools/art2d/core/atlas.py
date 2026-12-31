"""Pack frames into one atlas with its animation.v3 document, and read one back."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .io import InputError, decode_rgba, json_text, pinned_bytes, png_bytes, read_json, sha256_bytes
from .schema import validate

GUTTER = 1  # empty pixels around every cell, so filtering never reads a neighbour


def pack(name: str, frame_names: list[str], frames: np.ndarray, anchor: tuple[float, float],
         clips: dict[str, dict[str, Any]], sampling: str) -> dict[str, bytes | str]:
    """Files ``atlas.png`` and ``animation.json``."""
    count, height, width = frames.shape[:3]
    columns = math.ceil(math.sqrt(count * height / width))
    columns = min(count, max(1, columns))
    cell_w, cell_h = width + 2 * GUTTER, height + 2 * GUTTER
    atlas = np.zeros((math.ceil(count / columns) * cell_h, columns * cell_w, 4), np.uint8)
    entries = []
    for index, frame in enumerate(frames):
        x, y = index % columns * cell_w + GUTTER, index // columns * cell_h + GUTTER
        atlas[y:y + height, x:x + width] = frame
        entries.append({"name": frame_names[index], "rect": [x, y, width, height]})
    image = png_bytes(atlas)
    doc = {"schema": "art2d.animation.v3", "name": name, "size": [width, height], "anchor": list(anchor),
           "sampling": sampling,
           "atlas": {"path": "atlas.png", "sha256": sha256_bytes(image), "size": [atlas.shape[1], atlas.shape[0]]},
           "frames": entries, "clips": clips}
    return {"atlas.png": image, "animation.json": json_text(validate(doc, "animation.v3"))}


@dataclass
class Animation:
    doc: dict[str, Any]
    image: bytes


def load_animation(path: str | Path) -> Animation:
    """Read animation.json and its pinned atlas; frames, clips and events must agree."""
    path = Path(path)
    doc = validate(read_json(path), "animation.v3")
    image = pinned_bytes(path.parent, doc["atlas"], "atlas")
    height, width = decode_rgba(image, "atlas").shape[:2]
    if [width, height] != doc["atlas"]["size"]:
        raise InputError(f"atlas is {width}x{height}, animation.json says {doc['atlas']['size']}")
    for frame in doc["frames"]:
        x, y, w, h = frame["rect"]
        if x + w > width or y + h > height or [w, h] != doc["size"]:
            raise InputError(f"frame {frame['name']!r} does not fit the atlas or the frame size")
    for name, clip in doc["clips"].items():
        count = len(clip["frames"])
        if len(clip["durationsMs"]) != count or max(clip["frames"]) >= len(doc["frames"]) \
                or any(event["frame"] >= count for event in clip.get("events", ())):
            raise InputError(f"clip {name!r} has frames, durations or events that do not match")
    return Animation(doc, image)
