"""Native Material Maker .ptex JSON graph authoring and parameter helpers (stdlib-only, Class 0)."""

from __future__ import annotations

import copy
import json
import math
import os
import re
from collections import defaultdict, deque
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .catalog import (
    Catalog,
    FORBIDDEN_NODE_TYPES,
    MATERIAL_OUTPUT_TYPES,
    NodeDef,
    load_lenient_json,
    parse_mmg_data,
    validate_generic_size,
)

HEX_COLOR_RE = re.compile(r"^#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")

# (x, y, left slope, right slope) for each point of a Material Maker curve.
CURVE_PRESETS: dict[str, tuple[tuple[float, float, float, float], ...]] = {
    "linear": ((0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 0.0)),
    "ease_in": ((0.0, 0.0, 0.0, 0.0), (1.0, 1.0, 2.0, 0.0)),
    "ease_out": ((0.0, 0.0, 0.0, 2.0), (1.0, 1.0, 0.0, 0.0)),
    "ease_in_out": ((0.0, 0.0, 0.0, 0.0), (1.0, 1.0, 0.0, 0.0)),
    # Two points at the same x would divide by zero in the generated shader.
    "step": ((0.0, 0.0, 0.0, 0.0), (0.499, 0.0, 0.0, 0.0), (0.501, 1.0, 0.0, 0.0), (1.0, 1.0, 0.0, 0.0)),
}


def create_empty(label: str = "material", size: int = 10) -> dict[str, Any]:
    """Create a minimal valid .ptex graph containing a Static PBR Material node."""
    size_exp = _parse_size(size)
    return {
        "connections": [],
        "label": label,
        "name": re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_") or "material",
        "node_position": {"x": 0, "y": 0},
        "nodes": [
            {
                "export_paths": {},
                "name": "Material",
                "node_position": {"x": 400, "y": 0},
                "parameters": {
                    "albedo_color": {"a": 1.0, "b": 1.0, "g": 1.0, "r": 1.0, "type": "Color"},
                    "ao": 1.0,
                    "depth_scale": 0.5,
                    "emission_energy": 1.0,
                    "flags_transparent": False,
                    "metallic": 0.0,
                    "normal": 1.0,
                    "roughness": 1.0,
                    "size": size_exp,
                    "sss": 0.0,
                },
                "seed_int": 0,
                "type": "material",
            }
        ],
        "parameters": {},
        "type": "graph",
    }


def load_ptex(path: str | Path, *, strict_shapes: bool = True) -> dict[str, Any]:
    data = load_lenient_json(path)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: .ptex root must be a JSON object")
    if strict_shapes:
        for key in ("nodes", "connections"):
            items = data.get(key, [])
            if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
                raise ValueError(f"{path}: {key!r} must be a list of JSON objects")
            for index, item in enumerate(items):
                for field in ("name", "type") if key == "nodes" else ("from", "to"):
                    if field in item and not isinstance(item[field], str):
                        raise ValueError(f"{path}: {key}[{index}].{field} must be a string")
                for field in () if key == "nodes" else ("from_port", "to_port"):
                    if field in item and (not isinstance(item[field], int) or isinstance(item[field], bool)):
                        raise ValueError(f"{path}: {key}[{index}].{field} must be an integer")
    return data


def save_ptex(doc: dict[str, Any], path: str | Path) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
    payload = json.dumps(doc, indent=2, allow_nan=False) + "\n"
    try:
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, dest)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return dest


def get_node(doc: dict[str, Any], name: str) -> dict[str, Any]:
    for node in doc.get("nodes", []):
        if isinstance(node, dict) and node.get("name") == name:
            return node
    raise KeyError(f"Node not found: {name!r}")


def find_material_node(doc: dict[str, Any]) -> dict[str, Any] | None:
    for node in doc.get("nodes", []):
        if isinstance(node, dict) and isinstance(node.get("type"), str) and node["type"] in MATERIAL_OUTPUT_TYPES:
            return node
    return None


def _unique_name(doc: dict[str, Any], base: str) -> str:
    existing = {n.get("name") for n in doc.get("nodes", []) if isinstance(n, dict)}
    clean = re.sub(r"[^A-Za-z0-9_]+", "_", base).strip("_") or "node"
    if clean not in existing:
        return clean
    idx = 2
    while f"{clean}_{idx}" in existing:
        idx += 1
    return f"{clean}_{idx}"


def _parse_hex_rgba(text: str) -> dict[str, Any]:
    m = HEX_COLOR_RE.match(text.strip())
    if not m:
        raise ValueError(f"Invalid hex color {text!r}; expected #RRGGBB or #RRGGBBAA")
    raw = m.group(1)
    r = int(raw[0:2], 16) / 255.0
    g = int(raw[2:4], 16) / 255.0
    b = int(raw[4:6], 16) / 255.0
    a = int(raw[6:8], 16) / 255.0 if len(raw) == 8 else 1.0
    return {"a": round(a, 6), "b": round(b, 6), "g": round(g, 6), "r": round(r, 6), "type": "Color"}


def _number(raw: Any) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"Expected a number, got {raw!r}")
    try:
        value = float(raw)
    except OverflowError as exc:
        raise ValueError("Number outside floating-point range") from exc
    if not math.isfinite(value):
        raise ValueError(f"Non-finite number {raw!r}")
    return value


def _integer(raw: Any) -> int:
    value = _number(raw)
    if not value.is_integer():
        raise ValueError(f"Expected an integer, got {raw!r}")
    return int(raw)


def _parse_integer(raw: Any) -> int:
    if not isinstance(raw, str):
        return _integer(raw)
    # Check CLI input before float conversion can round a fractional size up.
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"Expected an integer, got {raw!r}") from exc
    if not math.isfinite(value) or value != value.to_integral_value():
        raise ValueError(f"Expected a finite integer, got {raw!r}")
    return int(value)


def _parse_size(raw: Any, *, stored: bool = False) -> int:
    val = _parse_integer(raw)
    if stored:
        # Material Maker reads a stored size as an exponent, so 1024 would mean 2**1024 pixels.
        if 0 <= val <= 14:
            return val
        raise ValueError(f"Invalid stored size {raw!r}; use exponent 0..14, not pixels")
    if 7 <= val <= 12:
        return val
    if 128 <= val <= 4096 and (val & (val - 1)) == 0:
        return val.bit_length() - 1
    raise ValueError(f"Invalid size {raw!r}; use exponent 7..12 or power-of-two 128..4096")


def parse_color(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        if raw.get("type", "Color") != "Color":
            raise ValueError("Expected a Color object")
        return {
            "a": _number(raw.get("a", 1.0)),
            "b": _number(raw.get("b")),
            "g": _number(raw.get("g")),
            "r": _number(raw.get("r")),
            "type": "Color",
        }
    if not isinstance(raw, str):
        raise ValueError("Expected a color object or color string")
    text = raw.strip()
    if text.startswith("{"):
        return parse_color(json.loads(text))
    if text.startswith("#"):
        return _parse_hex_rgba(text)
    parts = text.split(",")
    if len(parts) in (3, 4):
        vals = [_number(float(p)) for p in parts]
        if max(vals) > 1.0:
            vals = [v / 255.0 for v in vals]
        a = vals[3] if len(vals) == 4 else 1.0
        return {"a": round(a, 6), "b": round(vals[2], 6), "g": round(vals[1], 6), "r": round(vals[0], 6), "type": "Color"}
    raise ValueError(f"Invalid color {raw!r}; use #RRGGBB, #RRGGBBAA, r,g,b[,a], or JSON dict")


def parse_gradient(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        pts = raw.get("points")
        if raw.get("type", "Gradient") != "Gradient" or not isinstance(pts, list) or not pts:
            raise ValueError("Gradient must include a non-empty 'points' list")
        for point in pts:
            if not isinstance(point, dict):
                raise ValueError("Each gradient point must be an object")
            for key in ("r", "g", "b", "a", "pos"):
                _number(point.get(key))
        return {
            "interpolation": _integer(raw.get("interpolation", 1)),
            "points": pts,
            "type": "Gradient",
        }
    if not isinstance(raw, str):
        raise ValueError("Expected a gradient object or gradient string")
    text = raw.strip()
    if text.startswith("{"):
        return parse_gradient(json.loads(text))
    points: list[dict[str, float]] = []
    for entry in text.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        if ":" not in entry:
            raise ValueError(f"Invalid gradient stop {entry!r}; expected pos:#RRGGBB")
        pos_s, col_s = entry.split(":", 1)
        pos = _number(float(pos_s))
        col = parse_color(col_s.strip())
        points.append({"a": col["a"], "b": col["b"], "g": col["g"], "pos": pos, "r": col["r"]})
    if not points:
        raise ValueError(f"Empty gradient {raw!r}")
    points.sort(key=lambda pt: pt["pos"])
    return {"interpolation": 1, "points": points, "type": "Gradient"}


def parse_curve(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        text = raw.strip()
        preset = CURVE_PRESETS.get(text.lower())
        if preset is not None:
            return {"points": [{"ls": ls, "rs": rs, "x": x, "y": y} for x, y, ls, rs in preset], "type": "Curve"}
        if not text.startswith("{"):
            raise ValueError(f"Invalid curve {raw!r}; use a JSON object or one of {sorted(CURVE_PRESETS)}")
        raw = json.loads(text)
    if not isinstance(raw, dict):
        raise ValueError("Expected curve object")
    return raw


def parse_param_value(raw: Any, ptype: str | None = None, *, stored: bool = False) -> Any:
    """Parse a parameter, allowing CLI shorthand only outside stored .ptex data."""
    pt = (ptype or "").lower()
    if stored and isinstance(raw, str) and pt not in ("string", "str", "text"):
        raise ValueError(f"Expected {pt}, got a string")
    if pt == "color":
        return parse_color(raw)
    if pt == "gradient":
        return parse_gradient(raw)
    if pt == "size":
        return _parse_size(raw, stored=stored)
    if pt in ("boolean", "bool"):
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str):
            low = raw.strip().lower()
            if low in ("true", "1", "yes", "on"):
                return True
            if low in ("false", "0", "no", "off"):
                return False
        raise ValueError(f"Invalid boolean {raw!r}")
    if pt in ("enum", "int", "config_control"):
        return _parse_integer(raw)
    if pt in ("float", "named_parameter"):
        return _number(float(raw) if isinstance(raw, str) else raw)
    if pt == "curve":
        return parse_curve(raw)
    if pt in ("lattice", "pixels", "polygon", "polyline", "splines", "dict"):
        obj = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(obj, dict):
            raise ValueError(f"Expected {pt} object")
        return obj
    if pt in ("string", "str", "text"):
        if not isinstance(raw, str):
            raise ValueError("Expected a string")
        return raw

    # Untyped fallback inference (JSON literal, hex color, gradient shorthand, bool, number).
    if isinstance(raw, (dict, list, bool, int, float)):
        if isinstance(raw, float):
            return _number(raw)
        return raw
    text = str(raw).strip()
    if HEX_COLOR_RE.match(text):
        return _parse_hex_rgba(text)
    if ";" in text and "#" in text and ":" in text:
        return parse_gradient(text)
    low = text.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if text.startswith(("{", "[")):
        return json.loads(text)
    try:
        val = float(text)
    except ValueError:
        return text
    return int(text) if re.fullmatch(r"-?\d+", text) else _number(val)


def node_definition(node: dict[str, Any], catalog: Catalog) -> NodeDef | None:
    """Resolve an instance schema, including an inline shader's own declarations."""
    if "generic_size" in node:
        validate_generic_size(node["generic_size"])
    ntype = str(node.get("type", ""))
    if ntype == "shader" and "shader_model" in node:
        return parse_mmg_data(ntype, node)
    return catalog.inspect(ntype)


def parameter_types(nd_def: NodeDef | None, generic_size: int | None, catalog: Catalog) -> dict[str, str] | None:
    """Return the declared instance types, or None for nodes without a schema."""
    if nd_def is None or (nd_def.node_type == "shader" and not nd_def.parameters):
        return None
    types = {name: p.type for name, p in nd_def.param_map(generic_size).items()}
    # The minimal offline schema omits this float used by all starter recipes.
    if catalog.source == "fallback" and nd_def.node_type == "fbm2":
        types.setdefault("offset", "float")
    return types


def _check_seed(seed: Any) -> int:
    if type(seed) is not int or seed < 0:
        raise ValueError(f"Invalid seed {seed!r}; expected a non-negative integer")
    return seed


def add_node(
    doc: dict[str, Any],
    node_type: str,
    name: str | None = None,
    params: dict[str, Any] | None = None,
    pos: tuple[float, float] | None = None,
    catalog: Catalog | None = None,
    generic_size: int | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    if seed is not None:
        _check_seed(seed)
    node_name = _unique_name(doc, name or node_type)
    defaults: dict[str, Any] = {}
    if generic_size is not None:
        validate_generic_size(generic_size)
    nd_def = catalog.inspect(node_type) if catalog else None
    if nd_def is not None:
        for pname, pdef in nd_def.param_map(generic_size).items():
            # Material Maker creates nodes with the .mmg instance values, not the shader model defaults.
            default = nd_def.instance_defaults.get(pname)
            if default is None:
                default = pdef.default
            if default is not None:
                defaults[pname] = json.loads(json.dumps(default, allow_nan=False))
    if params:
        if catalog is None:
            catalog = Catalog()
            nd_def = catalog.inspect(node_type)
        types = parameter_types(nd_def, generic_size, catalog)
        for k, v in params.items():
            if types is not None and k not in types:
                raise ValueError(f"Unknown parameter {node_name}.{k}")
            defaults[k] = parse_param_value(v, types[k] if types is not None else None)
    node: dict[str, Any] = {
        "name": node_name,
        "node_position": {"x": float(pos[0]) if pos else 0.0, "y": float(pos[1]) if pos else 0.0},
        "parameters": defaults,
        "seed_int": 0 if seed is None else seed,
        "type": node_type,
    }
    if generic_size is not None:
        node["generic_size"] = generic_size
    if node_type == "buffer" and "lod" not in defaults:
        # Material Maker reads an unversioned buffer as the old lod-only format and ignores filter, mipmap and f32.
        node["version"] = 2
    if node_type in MATERIAL_OUTPUT_TYPES:
        node["export_paths"] = {}
    doc.setdefault("nodes", []).append(node)
    return node


def remove_node(doc: dict[str, Any], name: str) -> None:
    nodes = doc.get("nodes", [])
    before = len(nodes)
    doc["nodes"] = [n for n in nodes if not (isinstance(n, dict) and n.get("name") == name)]
    if len(doc["nodes"]) == before:
        raise KeyError(f"Node not found: {name!r}")
    doc["connections"] = [
        c for c in doc.get("connections", []) if c.get("from") != name and c.get("to") != name
    ]


def set_param(
    doc: dict[str, Any],
    node_name: str,
    param_name: str,
    value: Any,
    catalog: Catalog | None = None,
) -> Any:
    node = get_node(doc, node_name)
    if not isinstance(node.get("parameters", {}), dict):
        raise ValueError(f"{node_name}.parameters must be an object")
    catalog = catalog or Catalog()
    nd_def = node_definition(node, catalog)
    types = parameter_types(nd_def, node.get("generic_size"), catalog)
    # The seed is stored on the node itself, unless this node declares a parameter with that name.
    if param_name in ("seed", "seed_int") and param_name not in (
        types if types is not None else node.get("parameters", {})
    ):
        node["seed_int"] = _check_seed(_parse_integer(value))
        return node["seed_int"]
    ptype = None
    if types is not None:
        if param_name not in types:
            raise ValueError(f"Unknown parameter {node_name}.{param_name}")
        ptype = types[param_name]
    elif "parameters" in node:
        cur = node["parameters"].get(param_name)
        if isinstance(cur, dict) and cur.get("type") in ("Color", "Gradient"):
            ptype = str(cur["type"]).lower()
        elif isinstance(cur, bool):
            ptype = "boolean"
        elif param_name == "size":
            ptype = "size"
    coerced = parse_param_value(value, ptype)
    node.setdefault("parameters", {})[param_name] = coerced
    return coerced


def apply_overrides(doc: dict[str, Any], overrides: list[str], catalog: Catalog | None = None) -> list[dict[str, Any]]:
    applied: list[dict[str, Any]] = []
    if overrides and catalog is None:
        catalog = Catalog()
    for item in overrides:
        if "=" not in item:
            raise ValueError(f"Invalid override {item!r}; expected node.param=value")
        lhs, rhs = item.split("=", 1)
        if "." not in lhs:
            raise ValueError(f"Invalid override target {lhs!r}; expected node.param")
        node_name, param_name = lhs.split(".", 1)
        val = set_param(doc, node_name.strip(), param_name.strip(), rhs.strip(), catalog=catalog)
        applied.append({"node": node_name.strip(), "param": param_name.strip(), "value": val})
    return applied


def _resolve_port(node: dict[str, Any], port: int | str, catalog: Catalog, *, output: bool) -> int:
    """Return a port index from an index, a port name or a numeric string, checked against the node's schema."""
    side = "output" if output else "input"
    label = f"{node.get('name')} ({node.get('type')})"
    if isinstance(port, bool) or not isinstance(port, (int, str)):
        raise ValueError(f"Invalid {side} port {port!r} on {label}; expected an index or a name")
    if node.get("type") == "graph":
        nd_def: NodeDef | None = parse_mmg_data("graph", node)
    else:
        nd_def = node_definition(node, catalog)
    # Engine builtins such as switch have no schema, so only an index can be used with them.
    names: list[str] | None = None
    if nd_def is not None:
        size = node.get("generic_size")
        names = [p.name for p in (nd_def.expand_outputs(size) if output else nd_def.expand_inputs(size))]
    if isinstance(port, str):
        matches = [i for i, name in enumerate(names or []) if name == port] or [
            i for i, name in enumerate(names or []) if name.lower() == port.lower()
        ]
        if len(matches) > 1:
            raise ValueError(f"Ambiguous {side} port {port!r} on {label}; use one of the indexes {matches}")
        if matches:
            return matches[0]
        if not re.fullmatch(r"[0-9]+", port):
            raise ValueError(f"Unknown {side} port {port!r} on {label}; available: {names or 'indexes only'}")
        port = int(port)
    if port < 0 or (names is not None and port >= len(names)):
        count = "" if names is None else f"; node has {len(names)} {side} port(s): {names}"
        raise ValueError(f"Port out of range: {side} {port} on {label}{count}")
    return port


def connect(
    doc: dict[str, Any],
    from_node: str,
    from_port: int | str,
    to_node: str,
    to_port: int | str,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    """Link two ports. A catalog enables port names and rejects unknown nodes and out-of-range ports."""
    try:
        src, dst = get_node(doc, from_node), get_node(doc, to_node)
    except KeyError as exc:
        if catalog is None:
            raise
        raise ValueError(exc.args[0]) from exc
    if catalog is not None:
        from_port = _resolve_port(src, from_port, catalog, output=True)
        to_port = _resolve_port(dst, to_port, catalog, output=False)
    else:
        from_port, to_port = int(from_port), int(to_port)
    # Material Maker allows one incoming edge per destination port.
    doc["connections"] = [
        c for c in doc.get("connections", []) if not (c.get("to") == to_node and c.get("to_port") == to_port)
    ]
    edge = {
        "from": from_node,
        "from_port": from_port,
        "to": to_node,
        "to_port": to_port,
    }
    doc["connections"].append(edge)
    return edge


def disconnect(
    doc: dict[str, Any],
    to_node: str,
    to_port: int,
    from_node: str | None = None,
    from_port: int | None = None,
) -> int:
    conns = doc.get("connections", [])
    kept = []
    removed = 0
    for c in conns:
        match_to = c.get("to") == to_node and c.get("to_port") == to_port
        match_from = (from_node is None or c.get("from") == from_node) and (
            from_port is None or c.get("from_port") == from_port
        )
        if match_to and match_from:
            removed += 1
        else:
            kept.append(c)
    doc["connections"] = kept
    return removed


def _material_inputs(mat: dict[str, Any], catalog: Catalog) -> dict[str, int]:
    nd_def = node_definition(mat, catalog)
    if nd_def is None:
        return {}
    return {
        port.name.removesuffix("_tex"): index
        for index, port in enumerate(nd_def.expand_inputs(mat.get("generic_size")))
    }


def _height_helper(doc: dict[str, Any], mat_name: str, port: int) -> str | None:
    """Return the auto-inserted invert node that feeds only this depth port, if any."""
    conns = doc.get("connections", [])
    for c in conns:
        if c.get("to") != mat_name or c.get("to_port") != port:
            continue
        name = str(c.get("from"))
        if (
            re.fullmatch(r"height_to_depth(_\d+)?", name)
            and any(n.get("name") == name and n.get("type") == "invert" for n in doc["nodes"])
            and sum(other.get("from") == name for other in conns) == 1
        ):
            return name
    return None


def wire_pbr(
    doc: dict[str, Any], mapping: dict[str, str], catalog: Catalog | None = None
) -> list[dict[str, Any]]:
    """Wire channels to the material node.

    ``depth`` is white=deep and wired as is; ``height`` is white=raised and goes through an invert node.
    """
    mat = find_material_node(doc)
    if mat is None:
        raise ValueError("Graph has no material output node")
    mat_name = str(mat["name"])
    catalog = catalog or Catalog()
    inputs = _material_inputs(mat, catalog)
    links: list[tuple[str, int, str, bool]] = []
    for channel, spec in mapping.items():
        key = channel.strip().lower().removesuffix("_tex")
        is_height = key == "height"
        if is_height:
            key = "depth"
        if key == "albedo" and mat["type"] == "material_unlit":
            key = "color"
        if key not in inputs:
            raise ValueError(f"Unsupported PBR channel {channel!r} for {mat['type']!r}; inputs: {sorted(inputs)}")
        if ":" in spec:
            src_node, src_port_s = spec.rsplit(":", 1)
            src_port = int(src_port_s)
        else:
            src_node, src_port = spec, 0
        links.append((src_node.strip(), src_port, key, is_height))
    edges = []
    for src, port, key, is_height in links:
        get_node(doc, src)
        if key == "depth":
            helper = _height_helper(doc, mat_name, inputs[key])
            if helper == src:
                helper = None  # The caller is using the helper as a source, so keep it.
            if is_height:
                if helper is None:
                    helper = add_node(doc, "invert", "height_to_depth")["name"]
                connect(doc, src, port, helper, 0, catalog)
                src, port = helper, 0
            elif helper is not None:
                remove_node(doc, helper)
        elif key == "metallic":
            types = parameter_types(node_definition(mat, catalog), mat.get("generic_size"), catalog) or {}
            # The scalar multiplies the texture, so zero would erase it.
            if "metallic" in types and (mat.get("parameters") or {}).get("metallic", 0.0) == 0.0:
                set_param(doc, mat_name, "metallic", 1.0, catalog)
        edges.append(connect(doc, src, port, mat_name, inputs[key], catalog))
    return edges


def auto_layout(doc: dict[str, Any], x_step: float = 280.0, y_step: float = 180.0) -> None:
    nodes = [n for n in doc.get("nodes", []) if isinstance(n, dict) and "name" in n]
    names = {str(n["name"]) for n in nodes}
    indeg: dict[str, int] = {nm: 0 for nm in names}
    adj: dict[str, list[str]] = defaultdict(list)
    for c in doc.get("connections", []):
        u, v = str(c.get("from", "")), str(c.get("to", ""))
        if u in names and v in names and u != v:
            adj[u].append(v)
            indeg[v] += 1

    depth: dict[str, int] = {nm: 0 for nm in names}
    q: deque[str] = deque(sorted(nm for nm, d in indeg.items() if d == 0))
    while q:
        u = q.popleft()
        for v in adj[u]:
            depth[v] = max(depth[v], depth[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)

    layers: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for n in nodes:
        layers[depth[str(n["name"])]].append(n)
    for layer_idx, group in sorted(layers.items()):
        group.sort(key=lambda nd: str(nd["name"]))
        offset = -(len(group) - 1) * y_step / 2.0
        for row_idx, nd in enumerate(group):
            nd["node_position"] = {"x": float(layer_idx * x_step), "y": float(offset + row_idx * y_step)}


def summarize(doc: dict[str, Any], catalog: Catalog | None = None) -> dict[str, Any]:
    mat = find_material_node(doc)
    mat_name = mat.get("name") if mat else None
    pbr_links: dict[str, dict[str, Any]] = {}
    if mat is not None and mat_name:
        inv_ports = {index: name for name, index in _material_inputs(mat, catalog or Catalog()).items()}
        for c in doc.get("connections", []):
            port = c.get("to_port")
            if c.get("to") == mat_name and isinstance(port, int) and port in inv_ports:
                pbr_links[inv_ports[port]] = {
                    "from": c.get("from"),
                    "from_port": c.get("from_port"),
                }
    return {
        "label": doc.get("label", ""),
        "name": doc.get("name", ""),
        "node_count": len(doc.get("nodes", [])),
        "connection_count": len(doc.get("connections", [])),
        "material_node": mat_name,
        "material_type": mat.get("type") if mat else None,
        "pbr_links": pbr_links,
        "nodes": [
            {
                "name": n.get("name"),
                "type": n.get("type"),
                "parameters": n.get("parameters", {}),
            }
            for n in doc.get("nodes", [])
            if isinstance(n, dict)
        ],
    }


# Required and optional fields of each apply_ops operation, besides "op".
_OP_FIELDS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "add_node": (frozenset({"type"}), frozenset({"name", "params", "pos", "seed", "generic_size"})),
    "remove_node": (frozenset({"name"}), frozenset()),
    "set": (frozenset({"node", "param", "value"}), frozenset()),
    "connect": (frozenset({"from", "from_port", "to", "to_port"}), frozenset()),
    "disconnect": (frozenset({"to", "to_port"}), frozenset({"from", "from_port"})),
    "wire_pbr": (frozenset({"mapping"}), frozenset()),
    "layout": (frozenset(), frozenset()),
}


def _check_op(op: Any) -> str:
    if not isinstance(op, dict):
        raise ValueError(f"operation must be an object, got {op!r}")
    kind = op.get("op")
    if not isinstance(kind, str) or kind not in _OP_FIELDS:
        raise ValueError(f"unknown op {kind!r}; expected one of {sorted(_OP_FIELDS)}")
    required, optional = _OP_FIELDS[kind]
    fields = set(op) - {"op"}
    if missing := required - fields:
        raise ValueError(f"missing field(s) {sorted(missing)}")
    if unknown := fields - required - optional:
        raise ValueError(f"unknown field(s) {sorted(map(str, unknown))}")
    for key in ("type", "name", "node", "param", "from", "to"):
        if key in op and (not isinstance(op[key], str) or not op[key]):
            raise ValueError(f"{key!r} must be a non-empty string")
    return kind


def _apply_op(doc: dict[str, Any], op: dict[str, Any], catalog: Catalog) -> dict[str, Any]:
    kind = _check_op(op)
    if kind == "add_node":
        ntype = op["type"]
        known = catalog.has(ntype) or (catalog.source == "fallback" and ntype in MATERIAL_OUTPUT_TYPES)
        if ntype in FORBIDDEN_NODE_TYPES or not known:
            raise ValueError(f"unknown or forbidden node type {ntype!r}")
        params, pos = op.get("params"), op.get("pos")
        if params is not None and not isinstance(params, dict):
            raise ValueError("'params' must be an object")
        if pos is not None:
            if not isinstance(pos, (list, tuple)) or len(pos) != 2:
                raise ValueError("'pos' must be [x, y]")
            pos = (_number(pos[0]), _number(pos[1]))
        # A silent rename would make later operations target the wrong node.
        if "name" in op and _unique_name(doc, op["name"]) != op["name"]:
            raise ValueError(f"node name {op['name']!r} is already used or has characters outside A-Z a-z 0-9 _")
        node = add_node(
            doc, ntype, op.get("name"), params, pos, catalog, op.get("generic_size"), seed=op.get("seed")
        )
        return {"name": node["name"], "type": ntype}
    if kind == "remove_node":
        remove_node(doc, op["name"])
        return {"name": op["name"]}
    if kind == "set":
        value = set_param(doc, op["node"], op["param"], op["value"], catalog)
        return {"node": op["node"], "param": op["param"], "value": value}
    if kind == "connect":
        return dict(connect(doc, op["from"], op["from_port"], op["to"], op["to_port"], catalog))
    if kind == "disconnect":
        if "from_port" in op and "from" not in op:
            raise ValueError("'from_port' requires 'from'")
        ends: dict[str, Any] = {}
        for side in ("to", "from"):
            if side not in op:
                continue
            node = get_node(doc, op[side])
            ends[f"{side}_node"] = op[side]
            port = op.get(f"{side}_port")
            if f"{side}_port" in op:
                # An index is matched as is, so that an existing out-of-range link can be removed.
                if type(port) is not int:
                    port = _resolve_port(node, port, catalog, output=side == "from")
                ends[f"{side}_port"] = port
        removed = disconnect(doc, **ends)
        if not removed:
            raise ValueError(f"no matching connection into {op['to']}:{op['to_port']}")
        return {"to": op["to"], "to_port": ends["to_port"], "removed": removed}
    if kind == "wire_pbr":
        mapping = op["mapping"]
        if not isinstance(mapping, dict) or not mapping or not all(
            isinstance(text, str) for item in mapping.items() for text in item
        ):
            raise ValueError("'mapping' must be a non-empty object of channel to 'node' or 'node:port'")
        return {"edges": wire_pbr(doc, mapping, catalog)}
    auto_layout(doc)
    return {"nodes": len(doc.get("nodes", []))}


def apply_ops(doc: dict[str, Any], ops: list[dict[str, Any]], catalog: Catalog) -> dict[str, Any]:
    """Apply operations in order and return a summary. If one fails, ``doc`` is restored and ValueError raised."""
    if not isinstance(ops, list):
        raise ValueError("ops must be a list of operations")
    snapshot = copy.deepcopy(doc)
    results: list[dict[str, Any]] = []
    counts: dict[str, int] = defaultdict(int)
    for index, op in enumerate(ops):
        try:
            result = _apply_op(doc, op, catalog)
        except Exception as exc:
            doc.clear()
            doc.update(snapshot)
            if isinstance(exc, (KeyError, ValueError)):
                kind = op.get("op") if isinstance(op, dict) else None
                raise ValueError(f"ops[{index}] ({kind}): {exc.args[0] if exc.args else exc}") from exc
            raise
        results.append({"op": op["op"], **result})
        counts[op["op"]] += 1
    return {
        "applied": len(results),
        "counts": dict(counts),
        "node_count": len(doc.get("nodes", [])),
        "connection_count": len(doc.get("connections", [])),
        "ops": results,
    }
