"""Two-material corner autotiles (Wang 16) whose joins are proven pixel for pixel.

One rule is evaluated on map coordinates: every map vertex holds a material, and a pixel takes
material 1 where the smooth blend of its cell's four corners, plus noise, passes one half. All
noise has whole cycles per tile and is evaluated with integer phases, so a tile drawn alone and
the same tile inside a map give the same pixels.
"""
from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import numpy as np

from ..core.colour import parse_hex_list
from ..core.io import InputError, child_path, json_text, load_rgba, png_bytes, sha256_bytes
from ..core.publish import check
from ..core.schema import validate

COLUMNS = 8
SEAM_RATIO = 1.5  # material changes across tile joins against changes inside tiles


class Noise:
    """A sum of sines with whole cycles per tile. ``detune`` adds half a cycle, which breaks wrapping."""

    def __init__(self, tile: int, seed: int, cycles: int, detune: bool = False) -> None:
        rng = random.Random(seed)
        self.tile = tile
        self.terms = []
        for _ in range(6):
            fx, fy = rng.randint(-cycles, cycles), rng.randint(-cycles, cycles)
            if fx == fy == 0:
                fx = 1
            self.terms.append((2 * fx + detune, 2 * fy + detune, rng.uniform(0.5, 1), rng.random() * 2 * math.pi))
        self.scale = 1 / sum(term[2] for term in self.terms)

    def __call__(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        total = np.zeros(np.broadcast(xs, ys).shape)
        for fx, fy, amplitude, phase in self.terms:
            turns = (fx * (2 * xs + 1) + fy * (2 * ys + 1)) % (4 * self.tile)
            total += amplitude * np.sin(2 * math.pi * turns / (4 * self.tile) + phase)
        return total * self.scale


class Tileset:
    """The drawing rule of one spec; ``paint`` draws any vertex grid at any pixel offset."""

    def __init__(self, spec: dict[str, Any], detune: bool = False) -> None:
        self.tile = spec["tileSize"]
        self.variants = spec.get("variants", 1)
        self.wobble = spec.get("wobble", 0.6)
        seed = spec.get("seed", 1)
        self.edge_noise = Noise(self.tile, seed, 2, detune)
        self.grain = [Noise(self.tile, seed * 1000 + 7 * v + 1, max(2, self.tile // 4), detune)
                      for v in range(self.variants)]
        self.ramps = [parse_hex_list(material["colors"]) for material in spec["materials"]]
        self.edge = parse_hex_list([spec["edge"]])[0] if "edge" in spec else None

    def paint(self, corners: np.ndarray, variant: np.ndarray, xs: np.ndarray, ys: np.ndarray
              ) -> tuple[np.ndarray, np.ndarray]:
        """RGBA and material of pixels at integer map coordinates. corners: (..., 4) tl, tr, bl, br."""
        u, v = ((xs % self.tile) + 0.5) / self.tile, ((ys % self.tile) + 0.5) / self.tile
        su, sv = (np.clip((t - 0.2) / 0.6, 0, 1) for t in (u, v))
        su, sv = su * su * (3 - 2 * su), sv * sv * (3 - 2 * sv)
        blend = ((corners[..., 0] * (1 - su) + corners[..., 1] * su) * (1 - sv)
                 + (corners[..., 2] * (1 - su) + corners[..., 3] * su) * sv)
        field = blend + self.wobble * self.edge_noise(xs, ys) * 4 * blend * (1 - blend) * 0.5
        material = (field > 0.5).astype(np.int64)
        rgba = np.full((*material.shape, 4), 255, np.uint8)
        for v_index, grain in enumerate(self.grain):
            value = grain(xs, ys)
            for m, ramp in enumerate(self.ramps):
                here = (material == m) & (variant == v_index)
                # the middle ramp colour covers most of the surface, the ends are accents
                level = np.clip(np.floor((value[here] * 0.5 + 0.5) * len(ramp)), 0, len(ramp) - 1).astype(int)
                rgba[here, :3] = ramp[level]
        if self.edge is not None:
            rgba[(blend > 0) & (blend < 1) & (np.abs(field - 0.5) < 1.2 / self.tile), :3] = self.edge
        return rgba, material

    def tiles(self) -> np.ndarray:
        """Every tile (16 * variants, T, T, 4), each drawn at local coordinates."""
        ys, xs = np.mgrid[0:self.tile, 0:self.tile]
        out = []
        for index in range(16 * self.variants):
            corners = np.array([index >> 3 & 1, index >> 2 & 1, index >> 1 & 1, index & 1])
            shape = (self.tile, self.tile)
            out.append(self.paint(np.broadcast_to(corners, (*shape, 4)), np.full(shape, index // 16), xs, ys)[0])
        return np.stack(out)


def tile_rows(vertices: np.ndarray, variants: int, seed: int) -> np.ndarray:
    """Tile indices for a grid of vertex materials."""
    v = vertices
    wang = v[:-1, :-1] * 8 + v[:-1, 1:] * 4 + v[1:, :-1] * 2 + v[1:, 1:]
    return wang + 16 * np.random.default_rng(seed).integers(0, variants, wang.shape)


def assemble(tiles: np.ndarray, rows: np.ndarray) -> np.ndarray:
    size = tiles.shape[1]
    return tiles[rows].transpose(0, 2, 1, 3, 4).reshape(rows.shape[0] * size, rows.shape[1] * size, 4)


def prove(rule: Tileset, tiles: np.ndarray, seed: int) -> dict[str, Any]:
    """Assemble a random map from ``tiles`` and compare it with the same map drawn in one piece."""
    vertices = np.random.default_rng(seed + 99).integers(0, 2, (17, 25))
    rows = tile_rows(vertices, rule.variants, seed)
    size = rule.tile
    ys, xs = np.mgrid[0:rows.shape[0] * size, 0:rows.shape[1] * size]
    cy, cx = ys // size, xs // size
    corners = np.stack([vertices[cy, cx], vertices[cy, cx + 1], vertices[cy + 1, cx], vertices[cy + 1, cx + 1]], -1)
    whole, material = rule.paint(corners, rows[cy, cx] // 16, xs, ys)
    flips_x, flips_y = material[:, 1:] != material[:, :-1], material[1:] != material[:-1]
    join_x, join_y = np.arange(1, xs.shape[1]) % size == 0, np.arange(1, xs.shape[0]) % size == 0
    across = np.concatenate([flips_x[:, join_x].ravel(), flips_y[join_y].ravel()]).mean()
    inside = np.concatenate([flips_x[:, ~join_x].ravel(), flips_y[~join_y].ravel()]).mean()
    return {"pixels": int(xs.size), "mismatches": int((assemble(tiles, rows) != whole).any(-1).sum()),
            "joinRatio": round(float(across / max(inside, 1e-9)), 3)}


def _tile_entries(spec: dict[str, Any], count: int) -> list[dict[str, Any]]:
    """Walkability: a tile is walkable when none of its corners is a blocked material; a blocked
    corner of a mixed tile collides on its quarter of the tile."""
    size = spec["tileSize"]
    half = size / 2
    walkable = [material.get("walkable", True) for material in spec["materials"]]
    entries = []
    for index in range(count):
        wang = [index >> 3 & 1, index >> 2 & 1, index >> 1 & 1, index & 1]
        blocked = [i for i, material in enumerate(wang) if not walkable[material]]
        entry: dict[str, Any] = {"index": index, "wang": wang, "variant": index // 16, "walkable": not blocked}
        if blocked:
            boxes = [(0, 0, size, size)] if len(blocked) == 4 else \
                [(i % 2 * half, i // 2 * half, half, half) for i in blocked]
            entry["collision"] = [dict(zip(("shape", "x", "y", "w", "h"), ("rect", *box))) for box in boxes]
        entries.append(entry)
    return entries


def build(spec: dict[str, Any], base: Path) -> tuple[dict[str, bytes | str], list[dict[str, Any]], dict[str, Any]]:
    """Files (tileset.png, tileset.json and, with ``map``, map.json plus its props), checks and summary."""
    validate(spec, "autotile.v1")
    rule = Tileset(spec)
    tiles = rule.tiles()
    seed = spec.get("seed", 1)
    proof = prove(rule, tiles, seed)
    control = prove(Tileset(spec, detune=True), Tileset(spec, detune=True).tiles(), seed)
    checks = [check("tiles-join-exactly", proof["mismatches"] == 0, proof["mismatches"], 0),
              check("detuned-control-is-caught", control["mismatches"] > 0, control["mismatches"], "> 0"),
              check("join-change-ratio", proof["joinRatio"] <= SEAM_RATIO, proof["joinRatio"], SEAM_RATIO)]
    size = rule.tile
    padded = np.concatenate([tiles, np.zeros((-len(tiles) % COLUMNS, size, size, 4), np.uint8)])
    image = png_bytes(assemble(padded, np.arange(len(padded)).reshape(-1, COLUMNS)))
    doc = {"schema": "art2d.tileset.v1", "name": spec["name"], "path": "tileset.png", "sha256": sha256_bytes(image),
           "tileSize": [size, size], "columns": COLUMNS, "materials": [m["name"] for m in spec["materials"]],
           "tiles": _tile_entries(spec, len(tiles))}
    if proof["mismatches"] == 0:
        doc["seamProof"] = {"pixels": proof["pixels"], "mismatches": 0}
    manifest = json_text(validate(doc, "tileset.v1"))
    files: dict[str, bytes | str] = {"tileset.png": image, "tileset.json": manifest}
    summary = {"name": spec["name"], "tiles": len(tiles)}
    if "map" in spec:
        files.update(_map_files(spec, rule, manifest, base))
        summary["map"] = "map.json"
    return files, checks, summary


def _map_files(spec: dict[str, Any], rule: Tileset, manifest: str, base: Path) -> dict[str, bytes | str]:
    """A map_bundle.v2 painted from map.vertices; every other field of ``map`` is copied into it."""
    source = dict(spec["map"])
    rows = source.pop("vertices")
    if len({len(row) for row in rows}) != 1 or len(rows[0]) < 2:
        raise InputError("map.vertices rows must have one length of at least 2")
    cells = tile_rows(np.array([[int(char) for char in row] for row in rows]), rule.variants, spec.get("seed", 1))
    files: dict[str, bytes | str] = {}
    props = {}
    for label, prop in source.pop("props", {}).items():
        if not isinstance(prop, dict) or not isinstance(prop.get("path"), str):
            raise InputError(f"map.props.{label} needs a path")
        data = png_bytes(load_rgba(child_path(base, prop["path"], f"prop {label}")))
        name = f"props/{len(props)}.png"
        files[name] = data
        props[label] = {**prop, "path": name, "sha256": sha256_bytes(data)}
    doc = {"schema": "art2d.map_bundle.v2", "id": spec["name"],
           "world": {"width": cells.shape[1] * rule.tile, "height": cells.shape[0] * rule.tile},
           "tileSize": [rule.tile, rule.tile], "actor": {"radius": rule.tile / 4},
           "tilesets": [{"id": spec["name"], "path": "tileset.json", "sha256": sha256_bytes(manifest.encode())}],
           "layers": [{"name": "ground", "tileset": spec["name"], "rows": cells.tolist()}], "props": props}
    clash = source.keys() & (doc.keys() - {"actor"})
    if clash:
        raise InputError(f"map sets fields that are derived: {', '.join(sorted(clash))}")
    files["map.json"] = json_text(validate({**doc, **source}, "map_bundle.v2"))
    return files
