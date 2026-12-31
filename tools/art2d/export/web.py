"""Atlas metadata for quick web prototypes: Canvas 2D source rects and Three.js texture transforms."""
from __future__ import annotations

from typing import Any

from ..core.atlas import Animation
from ..core.io import json_text


def export_web(animation: Animation) -> dict[str, bytes | str]:
    """<name>.png, <name>.canvas.json and <name>.three.json."""
    doc = animation.doc
    name, pixel = doc["name"], doc["sampling"] == "nearest"
    width, height = doc["atlas"]["size"]
    clips = {key: {"frames": clip["frames"], "durationsMs": clip["durationsMs"], "loop": clip["loop"],
                   "events": clip.get("events", [])} for key, clip in doc["clips"].items()}
    shared: dict[str, Any] = {"image": f"{name}.png", "imageSize": [width, height], "frameSize": doc["size"],
                              "anchor": doc["anchor"], "clips": clips}
    canvas = {"schema": "art2d.canvas_atlas.v1", **shared, "imageSmoothingEnabled": not pixel,
              "frames": [dict(zip(("name", "x", "y", "w", "h"), (frame["name"], *frame["rect"])))
                         for frame in doc["frames"]]}
    # Three.js puts v = 0 at the bottom of a texture loaded with its default flipY
    kind = "NearestFilter" if pixel else "LinearFilter"
    three = {"schema": "art2d.three_atlas.v1", **shared,
             "texture": {"magFilter": kind, "minFilter": kind, "generateMipmaps": False, "flipY": True,
                         "colorSpace": "srgb"},
             "center": [doc["anchor"][0] / doc["size"][0], 1 - doc["anchor"][1] / doc["size"][1]],
             "frames": [{"name": frame["name"], "offset": [x / width, 1 - (y + h) / height],
                         "repeat": [w / width, h / height]}
                        for frame in doc["frames"] for x, y, w, h in [frame["rect"]]]}
    return {f"{name}.png": animation.image, f"{name}.canvas.json": json_text(canvas),
            f"{name}.three.json": json_text(three)}
