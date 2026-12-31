"""Godot 4.8 text resources: SpriteFrames from an animation, TileSet and TileMapLayer scene from a map.

Resource paths are relative to the written files, so the folder can sit anywhere in a project.
"""
from __future__ import annotations

import colorsys
import hashlib
import math
import re
import struct
from typing import Any, Sequence

import numpy as np

from ..core.atlas import Animation
from ..core.io import InputError, json_text
from ..core.regions import merge_rects
from ..mapping.bundle import BLOCK, ONE_WAY, Bundle, Tileset, tile_shapes
from ..mapping.geometry import Ellipse, Rect, Shape, make_shape

LOOP_MODES = {"once": 0, "cycle": 1, "pingpong": 2}  # SpriteFrames.LOOP_NONE, LOOP_LINEAR, LOOP_PINGPONG
TEXTURE_FILTERS = {"inherit": None, "nearest": 1, "linear": 2}  # CanvasItem.TextureFilter
CORNERS = ("top_left_corner", "top_right_corner", "bottom_left_corner", "bottom_right_corner")
WALL = 64  # px thickness of the world-bounds walls, so a fast body does not tunnel


def text(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def number(value: float) -> str:
    value = float(value)
    return str(int(value)) if value.is_integer() else repr(round(value, 6))


def call(name: str, *values: float) -> str:
    return f"{name}({', '.join(number(v) for v in values)})"


def points(polygon: Sequence[Sequence[float]]) -> str:
    return call("PackedVector2Array", *(v for point in polygon for v in point))


def node_name(ident: str) -> str:
    return re.sub(r'[.:@/"%\\]', "_", ident)


class Writer:
    """Collects external and sub resources, then nodes, in the order Godot reads them."""

    def __init__(self, header: str) -> None:
        self.header = header
        self.external: list[str] = []
        self.sub: list[str] = []
        self.body: list[str] = []

    @staticmethod
    def _section(tag: str, fields: dict[str, Any]) -> str:
        return "\n".join([f"[{tag}]", *(f"{key} = {value}" for key, value in fields.items())]) + "\n"

    def ext(self, kind: str, path: str) -> str:
        ident = f"{len(self.external) + 1}_ext"
        self.external.append(f"[ext_resource type={text(kind)} path={text(path)} id={text(ident)}]\n")
        return f"ExtResource({text(ident)})"

    def resource(self, kind: str, **fields: Any) -> str:
        ident = f"{kind}_{len(self.sub) + 1}"
        self.sub.append(self._section(f"sub_resource type={text(kind)} id={text(ident)}", fields))
        return f"SubResource({text(ident)})"

    def node(self, name: str, kind: str, parent: str | None, fields: dict[str, Any] | None = None) -> str:
        """Add a node and return the path its children use as parent."""
        at = "" if parent is None else f" parent={text(parent)}"
        self.body.append(self._section(f"node name={text(name)} type={text(kind)}{at}", fields or {}))
        return "." if parent is None else name if parent == "." else f"{parent}/{name}"

    def main(self, fields: dict[str, Any]) -> None:
        self.body.append(self._section("resource", fields))

    def __str__(self) -> str:
        return "\n".join([f"[{self.header} format=3]\n", *(["".join(self.external)] if self.external else []),
                          *self.sub, *self.body])


# ---------------------------------------------------------------- animations

def export_animation(animation: Animation, texture_filter: str | None = None) -> dict[str, bytes | str]:
    """<name>.png, <name>.frames.tres, <name>.tscn and <name>.events.json."""
    doc = animation.doc
    name = doc["name"]
    out = Writer('gd_resource type="SpriteFrames"')
    atlas = out.ext("Texture2D", f"{name}.png")
    regions = [out.resource("AtlasTexture", atlas=atlas, region=call("Rect2", *frame["rect"]), filter_clip="true")
               for frame in doc["frames"]]
    clips, events = [], {}
    for clip_name, clip in doc["clips"].items():
        durations = clip["durationsMs"]
        tick = math.gcd(*durations)  # one frame at `speed` lasts `tick` ms, so durations are whole
        frames = ", ".join(f'{{\n"duration": {float(ms // tick)},\n"texture": {regions[index]}\n}}'
                           for index, ms in zip(clip["frames"], durations))
        clips.append(f'{{\n"frames": [{frames}],\n"loop": {LOOP_MODES[clip["loop"]]},\n'
                     f'"name": &{text(clip_name)},\n"speed": {1000 / tick!r}\n}}')
        events[clip_name] = [{**event, "timeMs": sum(durations[:event["frame"]])} for event in clip.get("events", [])]
    out.main({"animations": f"[{', '.join(clips)}]"})
    scene = Writer("gd_scene")
    first = next(iter(doc["clips"]))
    fields = {"sprite_frames": scene.ext("SpriteFrames", f"{name}.frames.tres"), "animation": f"&{text(first)}",
              "autoplay": text(first), "centered": "false",
              "offset": call("Vector2", -doc["anchor"][0], -doc["anchor"][1])}
    mode = TEXTURE_FILTERS[texture_filter or doc["sampling"]]
    if mode is not None:
        fields = {"texture_filter": mode, **fields}
    scene.node(node_name(name), "AnimatedSprite2D", None, fields)
    return {f"{name}.png": animation.image, f"{name}.frames.tres": str(out), f"{name}.tscn": str(scene),
            f"{name}.events.json": json_text({"schema": "art2d.events.v1", "name": name, "clips": events})}


# ---------------------------------------------------------------- maps

def _free_cells(size: tuple[int, int], shapes: list[Shape]) -> tuple[list[tuple[float, float]], list[list[int]]]:
    """Navigation mesh of a tile around its collision, as (vertices, quads) in tile pixels. Round and
    slanted shapes are avoided by their bounding box."""
    cuts = []
    for axis, side in enumerate(size):
        values = {0.0, float(side)}
        for shape in shapes:
            values |= {min(max(shape.bounds[i], 0.0), float(side)) for i in (axis, axis + 2)}
        cuts.append(sorted(values))
    xs, ys = cuts
    vertices: list[tuple[float, float]] = []
    quads = []
    for y0, y1 in zip(ys, ys[1:]):
        for x0, x1 in zip(xs, xs[1:]):
            middle = (x0 + x1) / 2, (y0 + y1) / 2
            if any(s.bounds[0] <= middle[0] <= s.bounds[2] and s.bounds[1] <= middle[1] <= s.bounds[3]
                   for s in shapes):
                continue
            quad = []
            for corner in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                if corner not in vertices:
                    vertices.append(corner)
                quad.append(vertices.index(corner))
            quads.append(quad)
    return vertices, quads


def _tile_source(out: Writer, tileset: Tileset, texture: str, terrain_set: int | None) -> str:
    doc = tileset.doc
    size = tuple(doc["tileSize"])
    half = size[0] / 2, size[1] / 2
    fields: dict[str, Any] = {"resource_name": text(doc["name"]), "texture": out.ext("Texture2D", texture),
                              "texture_region_size": call("Vector2i", *size)}
    for index, tile in sorted(tileset.tiles.items()):
        key = f"{index % doc['columns']}:{index // doc['columns']}/0"
        fields[key] = 0
        if terrain_set is not None:
            fields[f"{key}/terrain_set"] = terrain_set
            fields[f"{key}/terrain"] = int(np.bincount(tile["wang"]).argmax())
            for corner, material in zip(CORNERS, tile["wang"]):
                fields[f"{key}/terrains_peering_bit/{corner}"] = material
        shapes = [shape for shape in map(make_shape, tile_shapes(tile, size)) if shape is not None]
        for i, shape in enumerate(shapes):
            polygon = [(x - half[0], y - half[1]) for x, y in shape.polygon()]
            fields[f"{key}/physics_layer_0/polygon_{i}/points"] = points(polygon)
        vertices, quads = _free_cells(size, shapes)
        if quads:
            mesh = out.resource(
                "NavigationPolygon", vertices=points([(x - half[0], y - half[1]) for x, y in vertices]),
                polygons="Array[PackedInt32Array]([" + ", ".join(call("PackedInt32Array", *q) for q in quads) + "])")
            fields[f"{key}/navigation_layer_0/polygon"] = mesh
        # written for every tile: a missing value would read as false in the game
        fields[f"{key}/custom_data_0"] = str(tile.get("walkable", True)).lower()
    return out.resource("TileSetAtlasSource", **fields)


def _tileset(bundle: Bundle, textures: dict[str, str]) -> str:
    out = Writer('gd_resource type="TileSet"')
    fields: dict[str, Any] = {"tile_size": call("Vector2i", *bundle.doc["tileSize"]),
                              "physics_layer_0/collision_layer": 1}
    sources = {}
    terrain_sets = 0
    for source_id, (ident, tileset) in enumerate(bundle.tilesets.items()):
        terrain = None
        if all("wang" in tile for tile in tileset.tiles.values()):
            terrain, terrain_sets = terrain_sets, terrain_sets + 1
            fields[f"terrain_set_{terrain}/mode"] = 1  # TERRAIN_MODE_MATCH_CORNERS
            for i, material in enumerate(tileset.doc["materials"]):
                hue = hashlib.sha256(material.encode()).digest()[0] / 255
                fields[f"terrain_set_{terrain}/terrain_{i}/name"] = text(material)
                fields[f"terrain_set_{terrain}/terrain_{i}/color"] = call("Color", *colorsys.hsv_to_rgb(hue, .55, .85), 1)
        sources[f"sources/{source_id}"] = _tile_source(out, tileset, textures[ident], terrain)
    fields |= {"navigation_layer_0/layers": 1, "custom_data_layer_0/name": text("walkable"),
               "custom_data_layer_0/type": 1, **sources}  # TYPE_BOOL
    out.main(fields)
    return str(out)


def _tile_data(rows: np.ndarray, columns: int, source: int) -> str:
    """TileMapLayer.tile_map_data: a uint16 format 0, then x, y, source, atlas x, atlas y, alternative."""
    data = struct.pack("<H", 0) + b"".join(
        struct.pack("<hhHHHH", x, y, source, rows[y, x] % columns, rows[y, x] // columns, 0)
        for y, x in np.argwhere(rows >= 0).tolist())
    return f"PackedByteArray({', '.join(map(str, data))})"


def _collider(out: Writer, parent: str, name: str, shape: Shape, origin: tuple[float, float] = (0, 0),
              one_way: bool = False) -> None:
    ox, oy = origin
    extra = {"one_way_collision": "true"} if one_way else {}
    if isinstance(shape, Rect):
        x0, y0, x1, y1 = shape.bounds
        body = out.resource("RectangleShape2D", size=call("Vector2", x1 - x0, y1 - y0))
        at = call("Vector2", (x0 + x1) / 2 - ox, (y0 + y1) / 2 - oy)
        out.node(name, "CollisionShape2D", parent, {"position": at, "shape": body, **extra})
    elif isinstance(shape, Ellipse) and shape.rx == shape.ry:
        body = out.resource("CircleShape2D", radius=number(shape.rx))
        out.node(name, "CollisionShape2D", parent,
                 {"position": call("Vector2", shape.cx - ox, shape.cy - oy), "shape": body})
    else:
        out.node(name, "CollisionPolygon2D", parent,
                 {"polygon": points([(x - ox, y - oy) for x, y in shape.polygon()])})


def _scene(bundle: Bundle, props: dict[bytes, str], texture_filter: str) -> str:
    out = Writer("gd_scene")
    doc, (width, height) = bundle.doc, bundle.world
    mode = TEXTURE_FILTERS[texture_filter]
    root = out.node(node_name(doc["id"]), "Node2D", None, {} if mode is None else {"texture_filter": mode})
    if bundle.layers:
        tileset = out.ext("TileSet", f"{doc['id']}.tileset.tres")
        order = list(bundle.tilesets)
        for layer in bundle.layers:
            columns = bundle.tilesets[layer.tileset].doc["columns"]
            out.node(f"Layer_{layer.name}", "TileMapLayer", root,
                     {"tile_map_data": _tile_data(layer.rows, columns, order.index(layer.tileset)),
                      "tile_set": tileset})
    walls = out.node("WorldBounds", "StaticBody2D", root)
    for name, box in (("Left", (-WALL, -WALL, WALL, height + 2 * WALL)), ("Top", (-WALL, -WALL, width + 2 * WALL, WALL)),
                      ("Right", (width, -WALL, WALL, height + 2 * WALL)),
                      ("Bottom", (-WALL, height, width + 2 * WALL, WALL))):
        _collider(out, walls, name, Rect(*box))
    if bundle.regions:
        if len(bundle.regions) > 1:
            raise InputError("Godot export supports one walk region; join the polygons into one outline")
        area = out.node("WalkBounds", "StaticBody2D", root)
        out.node("Outline", "CollisionPolygon2D", area,
                 {"build_mode": 1, "polygon": points(bundle.regions[0].points.tolist())})  # BUILD_SEGMENTS
        for i, hole in enumerate(bundle.regions[0].holes):
            out.node(f"Hole{i}", "CollisionPolygon2D", area, {"polygon": points(hole.tolist())})
    if bundle.solids:
        body = out.node("Solids", "StaticBody2D", root)
        for i, solid in enumerate(bundle.solids):
            _collider(out, body, f"Solid{i}", solid)
    if bundle.materials is not None:
        body = out.node("Materials", "StaticBody2D", root)
        for label, code in (("Block", BLOCK), ("OneWay", ONE_WAY)):
            for i, rect in enumerate(merge_rects(bundle.materials == code)):
                _collider(out, body, f"{label}{i}", Rect(*(v * bundle.material_scale for v in rect)),
                          one_way=code == ONE_WAY)
    holder = out.node("Props", "Node2D", root, {"y_sort_enabled": "true"})
    textures = {data: out.ext("Texture2D", path) for data, path in props.items()}
    for item in bundle.objects:
        # one body per prop, at its ground point: it can be moved, freed or sorted on its own
        node = out.node(node_name(item.id), "StaticBody2D" if item.solid is not None else "Node2D", holder,
                        {"position": call("Vector2", item.x, item.y)})
        ax = item.size[0] - item.anchor[0] if item.flip else item.anchor[0]
        sprite = {"texture": textures[item.image], "centered": "false", "offset": call("Vector2", -ax, -item.anchor[1])}
        if item.scale != 1:
            sprite["scale"] = call("Vector2", item.scale, item.scale)
        if item.flip:
            sprite["flip_h"] = "true"
        out.node("Sprite", "Sprite2D", node, sprite)
        if item.solid is not None:
            _collider(out, node, "Shape", item.solid, (item.x, item.y))
    spawns = out.node("Spawns", "Node2D", root)
    for spawn in doc.get("spawns", []):
        out.node(node_name(spawn["id"]), "Marker2D", spawns, {"position": call("Vector2", spawn["x"], spawn["y"])})
    targets = out.node("Targets", "Node2D", root)
    for target in doc.get("targets", []):
        fields = {"position": call("Vector2", target["x"], target["y"])}
        if "reach" in target:
            fields["metadata/reach"] = repr(float(target["reach"]))
        out.node(node_name(target["id"]), "Marker2D", targets, fields)
    portals = out.node("Portals", "Node2D", root)
    for portal in doc.get("portals", []):
        area = out.node(node_name(portal["id"]), "Area2D", portals,
                        {"metadata/to": text(portal["to"])} if "to" in portal else {})
        zone = portal["trigger"]
        _collider(out, area, "Trigger", Rect(zone["x"], zone["y"], zone["w"], zone["h"]) if zone["shape"] == "rect"
                  else Ellipse(zone["cx"], zone["cy"], zone["r"], zone["r"]))
    return str(out)


def _check_names(doc: dict[str, Any]) -> None:
    for key in ("objects", "spawns", "targets", "portals"):
        names = [node_name(item["id"]).casefold() for item in doc.get(key, [])]
        if len(set(names)) != len(names):
            raise InputError(f"two {key} have the same node name")


def export_map(bundle: Bundle, texture_filter: str = "nearest") -> dict[str, bytes | str]:
    """<id>.tscn, <id>.tileset.tres and the images they use."""
    ident = bundle.doc["id"]
    _check_names(bundle.doc)
    files: dict[str, bytes | str] = {}
    if bundle.layers:
        textures = {key: f"{ident}.{key}.png" for key in bundle.tilesets}
        files |= {textures[key]: tileset.image for key, tileset in bundle.tilesets.items()}
        files[f"{ident}.tileset.tres"] = _tileset(bundle, textures)
    props: dict[bytes, str] = {}
    for item in bundle.objects:
        if item.image not in props:
            props[item.image] = f"{ident}.prop{len(props)}.png"
    files |= {path: data for data, path in props.items()}
    files[f"{ident}.tscn"] = _scene(bundle, props, texture_filter)
    return files
