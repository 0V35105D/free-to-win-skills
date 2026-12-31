"""Side-view levels: does the jump the controller has cross every gap the level needs?

The actor is a point at its feet and a jump is one parabola (apex jumpHeight, same-height range
jumpDistance) with full air control; walls beside an arc, head room and double jumps are not modelled.
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any

from ..core.publish import check
from ..core.schema import validate


def jump_reach(rise: float, height: float, distance: float) -> float:
    """The widest gap to a landing ``rise`` px higher (negative is lower), or -1 when it is too high."""
    if rise > height:
        return -1.0
    return distance / 2 * (1 + math.sqrt(1 - rise / height))


def validate_layout(doc: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Checks on a layout.v1 level and the surfaces reached from its spawns."""
    validate(doc, "layout.v1")
    physics = doc["physics"]
    spans = doc["spans"]
    breaks, edge = [], 0
    for index, span in enumerate(spans):
        if span["x0"] != edge or span["x1"] <= span["x0"] or (span["kind"] == "ground") != ("y" in span):
            breaks.append(index)
        edge = span["x1"]
    if edge != doc["width"]:
        breaks.append(len(spans))
    checks = [check("spans-are-contiguous", not breaks, breaks, "0..width without gaps; only ground has y")]
    if breaks:
        return checks, {}
    surfaces = [{"id": f"span-{i}", **span} for i, span in enumerate(spans) if span["kind"] == "ground"]
    surfaces += [dict(platform) for platform in doc.get("platforms", [])]

    def below(item: dict[str, Any]) -> int | None:
        """The surface an item stands on: the first at or under it, within a step."""
        under = [(surface["y"] - item["y"], i) for i, surface in enumerate(surfaces)
                 if surface["x0"] <= item["x"] <= surface["x1"] and 0 <= surface["y"] - item["y"] <= physics["stepUp"]]
        return min(under)[1] if under else None

    def crosses(a: dict[str, Any], b: dict[str, Any]) -> bool:
        gap = max(b["x0"] - a["x1"], a["x0"] - b["x1"], 0)
        rise = a["y"] - b["y"]
        return (gap == 0 and rise <= physics["stepUp"]) or \
            gap <= jump_reach(rise, physics["jumpHeight"], physics["jumpDistance"])

    standing = {item["id"]: below(item) for item in doc["spawns"] + doc.get("exits", [])}
    floating = [ident for ident, surface in standing.items() if surface is None]
    checks.append(check("spawns-and-exits-stand", not floating, floating, []))
    reached = {standing[spawn["id"]] for spawn in doc["spawns"]} - {None}
    queue = deque(reached)
    while queue:
        here = queue.popleft()
        for other in range(len(surfaces)):
            if other not in reached and crosses(surfaces[here], surfaces[other]):
                reached.add(other)
                queue.append(other)
    lost = [item["id"] for item in doc.get("exits", []) if standing[item["id"]] not in reached]
    checks.append(check("exits-reachable", not lost, lost, []))
    stranded = [surface["id"] for i, surface in enumerate(surfaces) if i not in reached]
    checks.append(check("surfaces-reachable", not stranded, stranded, []))
    return checks, {"reached": [surfaces[i]["id"] for i in sorted(reached)]}
