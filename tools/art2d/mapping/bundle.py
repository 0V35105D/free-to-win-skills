"""The one reader of map_bundle.v2: files, tiles, props and the shared blocking set.

The navigation proof and the exporters all take collision from ``Bundle.blockers``, so a map that is
proven walkable is exported with the same walls.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..core.colour import parse_hex
from ..core.io import InputError, decode_rgba, pinned_bytes, read_bytes, read_json, sha256_bytes
from ..core.regions import merge_rects
from ..core.schema import validate
from .geometry import Polygon, Rect, Shape, make_shape

FREE, BLOCK, ONE_WAY = 0, 1, 2


@dataclass
class Tileset:
    doc: dict[str, Any]
    image: bytes
    tiles: dict[int, dict[str, Any]]


@dataclass
class Layer:
    name: str
    tileset: str
    rows: np.ndarray  # tile index per cell, -1 empty


@dataclass
class MapObject:
    id: str
    x: float
    y: float
    scale: float
    flip: bool
    image: bytes
    size: tuple[int, int]
    anchor: tuple[float, float]
    solid: Shape | None


@dataclass
class Bundle:
    doc: dict[str, Any]
    sha256: str
    tilesets: dict[str, Tileset] = field(default_factory=dict)
    layers: list[Layer] = field(default_factory=list)
    objects: list[MapObject] = field(default_factory=list)
    solids: list[Shape] = field(default_factory=list)      # collision.solids and collision.rects
    tile_solids: list[Shape] = field(default_factory=list)
    regions: list[Polygon] = field(default_factory=list)   # walk areas; none means the whole world
    materials: np.ndarray | None = None                    # FREE, BLOCK or ONE_WAY per material pixel
    material_scale: int = 1

    @property
    def world(self) -> tuple[float, float]:
        return self.doc["world"]["width"], self.doc["world"]["height"]

    @property
    def blockers(self) -> list[Shape]:
        """Every blocking shape (N4 a-d); material pixels (N4 e) are in ``materials``."""
        return self.solids + self.tile_solids + [item.solid for item in self.objects if item.solid is not None]


def _unique(items: list[dict[str, Any]], what: str) -> None:
    ids = [item["id"] for item in items]
    if len(set(ids)) != len(ids):
        raise InputError(f"{what} ids are not unique")


def tile_shapes(tile: dict[str, Any], size: tuple[int, int]) -> list[dict[str, Any]]:
    """A tile's collision (N7): its own shapes, or its whole cell when walkable is false without shapes."""
    if tile.get("collision"):
        return tile["collision"]
    if tile.get("walkable") is False:
        return [{"shape": "rect", "x": 0, "y": 0, "w": size[0], "h": size[1]}]
    return []


def _footprint(item: dict[str, Any], prop: dict[str, Any]) -> Shape | None:
    """The blocking shape of a placed object (N6): scaled once, mirrored with flipX, never inflated."""
    foot = item.get("footprint", prop.get("footprint", {"shape": "none"}))
    if foot["shape"] == "none" or item.get("solid") is False:
        return None
    if not (foot.get("width") and foot.get("depth")):
        raise InputError(f"object {item['id']}: a footprint needs width and depth")
    k = 1 if foot.get("basis") == "world_px" else item.get("scale", 1)
    (ox, oy), turn = foot.get("offset", (0, 0)), foot.get("rotate", 0)
    if item.get("flipX"):
        ox, turn = -ox, -turn
    cx, cy, w, h = item["x"] + k * ox, item["y"] + k * oy, k * foot["width"], k * foot["depth"]
    if foot["shape"] == "ellipse":
        return make_shape({"shape": "ellipse", "cx": cx, "cy": cy, "rx": w / 2, "ry": h / 2, "rotate": turn})
    if not turn:
        return Rect(cx - w / 2, cy - h / 2, w, h)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    corners = ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))
    return Polygon([(cx + u * c - v * s, cy + u * s + v * c) for u, v in corners])


def _tile_solids(bundle: Bundle, tile_size: tuple[int, int]) -> list[Shape]:
    """Whole-pixel tile rects painted and merged; every other tile shape kept per placed tile (N7)."""
    tw, th = tile_size
    out: list[Shape] = []
    for layer in bundle.layers:
        mask = np.zeros((layer.rows.shape[0] * th, layer.rows.shape[1] * tw), bool)
        tiles = bundle.tilesets[layer.tileset].tiles
        for index in np.unique(layer.rows[layer.rows >= 0]).tolist():
            cells = np.argwhere(layer.rows == index)
            for shape in tile_shapes(tiles[index], tile_size):
                box = [shape.get(k) for k in "xywh"] if shape["shape"] == "rect" else []
                whole = bool(box) and all(float(v).is_integer() for v in box) and box[0] >= 0 and box[1] >= 0 \
                    and box[0] + box[2] <= tw and box[1] + box[3] <= th
                for row, col in cells.tolist():
                    if whole:
                        x, y, w, h = (int(v) for v in box)
                        mask[row * th + y:row * th + y + h, col * tw + x:col * tw + x + w] = True
                    else:
                        made = make_shape(shape, col * tw, row * th)
                        out += [made] if made else []
        out += [Rect(*box) for box in merge_rects(mask)]
    return out


def _materials(base: Path, block: dict[str, Any], world: tuple[float, float]) -> tuple[np.ndarray, int]:
    image = decode_rgba(pinned_bytes(base, block, "materialMap"), "materialMap")
    scale = world[0] / image.shape[1]
    if scale < 1 or not float(scale).is_integer() or image.shape[0] * scale != world[1]:
        raise InputError("materialMap must cover the world in whole square pixels")
    known = image[..., 3] == 0
    codes = np.full(known.shape, FREE, np.uint8)
    for material in block["materials"].values():
        here = (image[..., 3] > 0) & (image[..., :3] == parse_hex(material["color"])).all(-1)
        if (here & known).any():
            raise InputError("two materials share one colour")
        known |= here
        kind = material["class"]
        if kind == "solid" or (kind in ("liquid", "hazard") and not material.get("walkable", False)):
            codes[here] = BLOCK
        elif kind == "one_way":
            codes[here] = ONE_WAY
    if not known.all():
        y, x = np.argwhere(~known)[0]
        raise InputError(f"materialMap pixel ({x}, {y}) matches no material")
    return codes, int(scale)


def load_bundle(path: str | Path) -> Bundle:
    """Read and cross-check a map; every referenced file must match its sha256."""
    path = Path(path)
    doc, base = validate(read_json(path), "map_bundle.v2"), path.parent
    bundle = Bundle(doc, sha256_bytes(read_bytes(path)))
    for key in ("tilesets", "objects", "spawns", "targets", "portals"):
        _unique(doc.get(key, []), key)
    tile_size = tuple(doc.get("tileSize", (1, 1)))
    if doc.get("layers") and "tileSize" not in doc:
        raise InputError("a map with tile layers needs tileSize")
    for ref in doc.get("tilesets", []):
        pinned_bytes(base, ref, f"tileset {ref['id']}")
        tileset_path = base / ref["path"]
        manifest = validate(read_json(tileset_path), "tileset.v1")
        if tuple(manifest["tileSize"]) != tile_size:
            raise InputError(f"tileset {ref['id']} has another tile size than the map")
        image = pinned_bytes(tileset_path.parent, manifest, f"tileset {ref['id']} image")
        height, width = decode_rgba(image, ref["id"]).shape[:2]
        tiles = {tile["index"]: tile for tile in manifest["tiles"]}
        if manifest["columns"] * tile_size[0] > width or \
                (max(tiles) // manifest["columns"] + 1) * tile_size[1] > height:
            raise InputError(f"tileset {ref['id']} lists tiles outside its image")
        if any(max(tile.get("wang", [0])) >= len(manifest["materials"]) for tile in tiles.values()):
            raise InputError(f"tileset {ref['id']} names a material it does not have")
        bundle.tilesets[ref["id"]] = Tileset(manifest, image, tiles)
    names = [layer["name"] for layer in doc.get("layers", [])]
    if len(set(names)) != len(names):
        raise InputError("layer names are not unique")
    for layer in doc.get("layers", []):
        if layer["tileset"] not in bundle.tilesets:
            raise InputError(f"layer {layer['name']} uses unknown tileset {layer['tileset']}")
        if len({len(row) for row in layer["rows"]}) != 1:
            raise InputError(f"layer {layer['name']} rows have different lengths")
        rows = np.array(layer["rows"], np.int64)
        if rows.shape[1] * tile_size[0] > bundle.world[0] or rows.shape[0] * tile_size[1] > bundle.world[1]:
            raise InputError(f"layer {layer['name']} is larger than the world")
        missing = set(np.unique(rows).tolist()) - bundle.tilesets[layer["tileset"]].tiles.keys() - {-1}
        if missing:
            raise InputError(f"layer {layer['name']} uses tiles the tileset lacks: {sorted(missing)[:5]}")
        bundle.layers.append(Layer(layer["name"], layer["tileset"], rows))
    images = {}
    for label, prop in doc.get("props", {}).items():
        data = pinned_bytes(base, prop, f"prop {label}")
        images[label] = data, decode_rgba(data, f"prop {label}").shape
    for item in doc.get("objects", []):
        if item["prop"] not in images:
            raise InputError(f"object {item['id']} uses unknown prop {item['prop']}")
        prop, (data, shape) = doc["props"][item["prop"]], images[item["prop"]]
        bundle.objects.append(MapObject(item["id"], item["x"], item["y"], item.get("scale", 1),
                                        item.get("flipX", False), data, (shape[1], shape[0]), tuple(prop["anchor"]),
                                        _footprint(item, prop)))
    collision = doc.get("collision", {})
    solids = [make_shape(solid) for solid in collision.get("solids", [])]
    solids += [make_shape(dict(zip(("shape", "x", "y", "w", "h"), ("rect", *rect))))
               for rect in collision.get("rects", []) if rect[2] > 0 and rect[3] > 0]
    bundle.solids = [solid for solid in solids if solid is not None]
    bundle.regions = [Polygon(walk["polygon"], walk.get("holes", ()), closed=False)
                      for walk in collision.get("walk", [])]
    bundle.tile_solids = _tile_solids(bundle, tile_size)
    if "materialMap" in doc:
        bundle.materials, bundle.material_scale = _materials(base, doc["materialMap"], bundle.world)
    return bundle
