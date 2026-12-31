"""Deterministic .ptex graph validator against Material Maker's node catalog (stdlib-only, Class 0)."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any

from .catalog import Catalog, FORBIDDEN_NODE_TYPES, MATERIAL_OUTPUT_TYPES, validate_generic_size
from .graph import node_definition, parameter_types, parse_param_value

# Scalar/color signals auto-cast in Material Maker's GLSL generator.
COLOR_SCALAR_TYPES = frozenset({"f", "rgb", "rgba"})
NORMAL_SOURCE_HINTS = ("normal", "bump", "bevel", "blend")


def _ports_compatible(src_type: str | None, dst_type: str | None) -> bool:
    if not src_type or not dst_type:
        return True
    if src_type == dst_type:
        return True
    if src_type in COLOR_SCALAR_TYPES and dst_type in COLOR_SCALAR_TYPES:
        return True
    if {src_type, dst_type} <= {"tex3d", "tex3d_gs"}:
        return True
    if {src_type, dst_type} <= {"sdf3d", "sdf3dc"}:
        return True
    return False


# Older Material Maker examples retain parameters removed by later .mmg revisions.
# Accept these only when reading the corresponding node, never as new overrides.
_LEGACY_PARAMS = {
    "material": {
        "ao_light_affect": "float", "normal_scale": "float", "resolution": "enum",
        "subsurf_scatter_strength": "float",
    },
    "combine": {"color": "color", "name": "enum"},
    "normal_map": {"amount": "float", "param3": "enum", "size": "enum"},
    "warp": {"epsilon": "float"},
    "tiler": {"select_inputs": "enum"},
    "sdrhombus": {"r": "float"},
    "sdboolean": dict.fromkeys(("bevel", "cx", "cy", "h", "r", "w"), "float"),
}
_LEGACY_SHADER_FLOATS = {
    "Rotate": ("a", "x", "y", "z"),
    "Translate": ("z",),
    "sdBox": ("r",),
    "Extrusion": ("a", "s", "x", "y", "z"),
}

# Animated transforms in Material Maker use $time or $ratio, sometimes scaled.
_SCALE = r"[0-9]+(?:\.[0-9]+)?"
_TRANSFORM_EXPRESSION = re.compile(rf"(?:{_SCALE}\*)?\$(?:time|ratio)(?:\*{_SCALE})?")

# Node types whose detail is lost when a low-opacity Normal blend puts them over noise.
_STRUCTURAL_TYPE = re.compile(r"shape|(?:bricks|weave|tiles|voronoi|sd).*")
_NOISE_TYPE = re.compile(r"perlin|simplex|dirt|(?:fbm|noise).*")
_MIN_STRUCTURE_OPACITY = 0.35
_DEPTH_PORT = 6


def _check_parameters(node: dict[str, Any], types: dict[str, str] | None, findings: list[dict[str, str]]) -> None:
    params = node.get("parameters", {})
    name = node["name"]
    ntype = node["type"]
    if not isinstance(params, dict):
        raise ValueError("parameters must be an object")
    if types is None:
        # Dynamic engine builtins and custom shaders may have no declared schema.
        return
    legacy = _LEGACY_PARAMS.get(ntype, {})
    if ntype == "shader":
        model = str(node.get("shader_model", {}).get("name", ""))
        legacy = dict.fromkeys(_LEGACY_SHADER_FLOATS.get(model, ()), "float")
    for key, value in params.items():
        path = f"{name}.parameters.{key}"
        ptype = types.get(key, legacy.get(key))
        if ptype is None:
            findings.append({
                "severity": "error",
                "code": "UNKNOWN_PARAM",
                "object": path,
                "detail": f"unknown parameter {key!r} for {ntype!r}",
            })
            continue
        if (
            ptype == "float"
            and ntype in ("rotate", "scale", "transform2", "translate")
            and isinstance(value, str)
            and _TRANSFORM_EXPRESSION.fullmatch(value)
        ):
            continue
        if ptype in ("float", "size", "enum") and isinstance(value, str) and value.startswith("$"):
            findings.append({
                "severity": "error",
                "code": "UNSUPPORTED_EXPRESSION",
                "object": path,
                "detail": (
                    f"expression {value!r} is not supported for a {ptype} parameter; replace it with a constant "
                    "before static baking (for $time animation, bake fixed values as separate frames or an atlas)"
                ),
            })
            continue
        try:
            parse_param_value(value, ptype, stored=True)
        except ValueError as exc:
            findings.append({
                "severity": "error",
                "code": "INVALID_PARAM_VALUE",
                "object": path,
                "detail": f"invalid {ptype} value: {exc}",
            })


def _graph_ports(node: dict[str, Any]) -> tuple[list[str] | None, list[str] | None]:
    """Extract port types from an embedded graph's input and output nodes."""
    ports: dict[str, list[str]] = {}
    children = node.get("nodes")
    for child in children if isinstance(children, list) else []:
        if not isinstance(child, dict) or not isinstance(child.get("ports"), list):
            continue
        name = child.get("name")
        if name in ("gen_inputs", "gen_outputs"):
            ports[name] = [str(p.get("type", "rgba")) for p in child["ports"] if isinstance(p, dict)]
    return ports.get("gen_inputs"), ports.get("gen_outputs")


def _ios_ports(node: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Return an ios node's (input, output) port types as seen by connections inside its own graph."""
    ports = node.get("ports")
    if not isinstance(ports, list) or not all(isinstance(p, dict) for p in ports):
        raise ValueError("ports must be a list of objects")
    # An undeclared type stays empty, which skips the compatibility check.
    types = [str(p.get("type") or "") for p in ports]
    name = node["name"]
    return ([] if name == "gen_inputs" else types), ([] if name == "gen_outputs" else types)


def _check_finite(obj: Any, path: str, findings: list[dict[str, str]]) -> None:
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_PARAM_VALUE",
                    "object": path,
                    "detail": f"non-finite float value {obj!r}",
                }
            )
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_finite(v, f"{path}.{k}", findings)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_finite(item, f"{path}[{idx}]", findings)


def _check_network_refs(obj: Any, path: str, findings: list[dict[str, str]]) -> None:
    if isinstance(obj, str):
        low = obj.strip().lower()
        if low.startswith("website:"):
            findings.append(
                {
                    "severity": "error",
                    "code": "FORBIDDEN_NETWORK_REF",
                    "object": path,
                    "detail": f"remote website reference {obj!r} is forbidden in Class-0 graphs",
                }
            )
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _check_network_refs(v, f"{path}.{k}", findings)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_network_refs(item, f"{path}[{idx}]", findings)


def _check_embedded_exports(obj: Any, path: str, findings: list[dict[str, str]], *, is_node: bool = True) -> None:
    """Reject export nodes and embedded exports, which let a .ptex write files outside the staging directory.

    Descends into every value whatever the node type, name or validity, so malformed nodes cannot hide a payload.
    """
    if isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_embedded_exports(item, f"{path}[{idx}]", findings, is_node=False)
        return
    if not isinstance(obj, dict):
        return
    ntype = obj.get("type")
    forbidden: list[str] = []
    if isinstance(ntype, str) and ntype in FORBIDDEN_NODE_TYPES:
        forbidden.append("export node")
    if is_node:
        sm = obj.get("shader_model")
        if "exports" in obj:
            forbidden.append("exports")
        if ntype != "shader" and "shader_model" in obj:
            forbidden.append("shader_model")
        if isinstance(sm, dict) and "exports" in sm:
            forbidden.append("shader_model.exports")
    if forbidden:
        findings.append(
            {
                "severity": "error",
                "code": "EMBEDDED_EXPORT_FORBIDDEN",
                "object": path or "<root>",
                "detail": f"embedded {', '.join(forbidden)} is forbidden on node type {ntype!r}",
            }
        )
    for key, value in obj.items():
        if key == "nodes" and isinstance(value, list):
            for idx, child in enumerate(value):
                name = child.get("name") if isinstance(child, dict) else None
                label = name if isinstance(name, str) and name else f"nodes[{idx}]"
                _check_embedded_exports(child, f"{path}/{label}" if path else label, findings)
        else:
            _check_embedded_exports(value, f"{path}.{key}" if path else key, findings, is_node=False)


def _upstream(sources: dict[str, list[str]], roots: set[str]) -> set[str]:
    """Return the roots and every node that reaches one of them."""
    seen = set(roots)
    stack = list(roots)
    while stack:
        for src in sources.get(stack.pop(), ()):
            if src not in seen:
                seen.add(src)
                stack.append(src)
    return seen


def _height_noise_notes(
    node_map: dict[str, dict[str, Any]], sources: dict[str, list[str]], feeds: dict[tuple[str, int], str]
) -> list[dict[str, str]]:
    """Flag Normal blends in a height chain that nearly hide a structural foreground behind noise."""

    def type_at(name: str, port: int) -> str:
        return str(node_map.get(feeds.get((name, port), ""), {}).get("type", ""))

    roots = {nm for nm, nd in node_map.items() if nd.get("type") == "normal_map2"}
    roots |= {
        src
        for (dst, port), src in feeds.items()
        if port == _DEPTH_PORT and str(node_map[dst].get("type")) in MATERIAL_OUTPUT_TYPES
    }
    notes = []
    for nm in sorted(_upstream(sources, roots)):
        nd = node_map[nm]
        params = nd.get("parameters")
        if nd.get("type") != "blend" or not isinstance(params, dict) or params.get("blend_type", 0) != 0:
            continue
        amount = params.get("amount")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not amount < _MIN_STRUCTURE_OPACITY:
            continue
        structure, noise = type_at(nm, 0), type_at(nm, 1)
        if _STRUCTURAL_TYPE.fullmatch(structure) and _NOISE_TYPE.fullmatch(noise):
            notes.append({
                "severity": "note",
                "code": "HEIGHT_DOMINATED_BY_NOISE",
                "object": nm,
                "detail": (
                    f"blend input 0 is the foreground and amount={amount} is its opacity, so {noise!r} on input 1 "
                    f"dominates the {structure!r} structure in the height chain; raise amount (e.g. 0.8) or swap inputs"
                ),
            })
    return notes


def _find_cycles(adj: dict[str, list[str]]) -> list[list[str]]:
    """Return sorted members of each cyclic strongly connected component (iterative Tarjan)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    cycles: list[list[str]] = []
    for root in sorted(adj):
        if root in index:
            continue
        index[root] = low[root] = len(index)
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(adj[root]))]
        while work:
            u, successors = work[-1]
            for v in successors:
                if v not in index:
                    index[v] = low[v] = len(index)
                    stack.append(v)
                    on_stack.add(v)
                    work.append((v, iter(adj.get(v, ()))))
                    break
                if v in on_stack:
                    low[u] = min(low[u], index[v])
            else:
                work.pop()
                if work:
                    parent = work[-1][0]
                    low[parent] = min(low[parent], low[u])
                if low[u] == index[u]:
                    cut = stack.index(u)
                    members = stack[cut:]
                    del stack[cut:]
                    on_stack.difference_update(members)
                    if len(members) > 1 or u in adj.get(u, ()):
                        cycles.append(sorted(members))
    return cycles


def validate_ptex(doc: Any, catalog: Catalog | None = None, *, require_material: bool = True) -> dict[str, Any]:
    """Validate a parsed .ptex dictionary and return a verdict report."""
    cat = catalog or Catalog()
    findings: list[dict[str, str]] = []
    if isinstance(doc, dict):
        _check_network_refs(doc, "<root>", findings)
        _check_embedded_exports(doc, "", findings)
        _check_finite(doc, "<root>", findings)
        if doc.get("type") != "graph":
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_SCHEMA",
                    "object": "<root>",
                    "detail": f"root type must be 'graph', got {doc.get('type')!r}",
                }
            )
        if "generic_size" in doc:
            try:
                validate_generic_size(doc["generic_size"])
            except ValueError as exc:
                findings.append({"severity": "error", "code": "INVALID_SCHEMA", "object": "<root>", "detail": str(exc)})
    stats = _validate_graph(doc, cat, findings, require_material=require_material)
    return _finalize(findings, stats)


def _validate_graph(
    doc: Any, cat: Catalog, findings: list[dict[str, str]], *, require_material: bool
) -> dict[str, Any]:
    """Append findings for one graph level (and, recursively, its inline graphs); return its stats."""
    if not isinstance(doc, dict):
        findings.append(
            {
                "severity": "error",
                "code": "INVALID_SCHEMA",
                "object": "<root>",
                "detail": "root must be a JSON object",
            }
        )
        return {"node_count": 0, "connection_count": 0}

    nodes = doc.get("nodes")
    conns = doc.get("connections")
    if not isinstance(nodes, list) or not isinstance(conns, list):
        findings.append(
            {
                "severity": "error",
                "code": "INVALID_SCHEMA",
                "object": "<root>",
                "detail": "root must contain 'nodes' list and 'connections' list",
            }
        )
        return {"node_count": 0, "connection_count": 0}

    node_map: dict[str, dict[str, Any]] = {}
    material_nodes: list[dict[str, Any]] = []
    ports: dict[str, tuple[list[str] | None, list[str] | None]] = {}
    for idx, nd in enumerate(nodes):
        if not isinstance(nd, dict):
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_SCHEMA",
                    "object": f"nodes[{idx}]",
                    "detail": "node entry must be a JSON object",
                }
            )
            continue
        name = nd.get("name")
        ntype = nd.get("type")
        if not isinstance(name, str) or not name:
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_SCHEMA",
                    "object": f"nodes[{idx}]",
                    "detail": "node missing non-empty string 'name'",
                }
            )
            continue
        if name in node_map:
            findings.append(
                {
                    "severity": "error",
                    "code": "DUPLICATE_NODE_NAME",
                    "object": name,
                    "detail": f"duplicate node name {name!r}",
                }
            )
            continue
        node_map[name] = nd

        if not isinstance(ntype, str) or not ntype:
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_SCHEMA",
                    "object": name,
                    "detail": "node missing non-empty string 'type'",
                }
            )
            continue
        # Material Maker loads any node with these keys as a graph, whatever its type says.
        hidden = [key for key in ("nodes", "connections") if key in nd]
        if ntype != "graph" and hidden:
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_SCHEMA",
                    "object": name,
                    "detail": f"{', '.join(hidden)} not allowed on non-graph node type {ntype!r}",
                }
            )
        # Forbidden types are already reported by _check_embedded_exports.
        known = ntype in FORBIDDEN_NODE_TYPES or cat.has(ntype)
        if not known and not (cat.source == "fallback" and ntype in MATERIAL_OUTPUT_TYPES):
            findings.append(
                {
                    "severity": "error",
                    "code": "UNKNOWN_NODE_TYPE",
                    "object": name,
                    "detail": f"unknown node type {ntype!r}",
                }
            )
        if ntype in MATERIAL_OUTPUT_TYPES:
            material_nodes.append(nd)
        try:
            nd_def = node_definition(nd, cat)
            gs = nd.get("generic_size")
            _check_parameters(nd, parameter_types(nd_def, gs, cat), findings)
            if nd_def is not None:
                ports[name] = (
                    [p.type for p in nd_def.expand_inputs(gs)],
                    [p.type for p in nd_def.expand_outputs(gs)],
                )
            elif ntype == "graph":
                ports[name] = _graph_ports(nd)
            elif ntype in ("ios", "gen_inputs", "gen_outputs"):
                ports[name] = _ios_ports(nd)
        except ValueError as exc:
            findings.append({
                "severity": "error",
                "code": "INVALID_SCHEMA",
                "object": name,
                "detail": str(exc),
            })
        if ntype == "graph":
            nested: list[dict[str, str]] = []
            _validate_graph(nd, cat, nested, require_material=False)
            for f in nested:
                obj = name if f["object"] == "<root>" else f"{name}/{f['object']}"
                findings.append({**f, "object": obj})

    if require_material and not material_nodes:
        findings.append(
            {
                "severity": "error",
                "code": "MISSING_MATERIAL_NODE",
                "object": "<root>",
                "detail": "no material output node found (expected type 'material' or variant)",
            }
        )

    connected_nodes: set[str] = set()
    adj: dict[str, list[str]] = defaultdict(list)
    sources: dict[str, list[str]] = defaultdict(list)
    feeds: dict[tuple[str, int], str] = {}
    used_inputs: set[tuple[str, int]] = set()
    albedo_connected: set[str] = set()
    metallic_connected: set[str] = set()
    opacity_connected: set[str] = set()
    normal_sources: dict[str, list[str]] = defaultdict(list)

    for cidx, conn in enumerate(conns):
        if not isinstance(conn, dict):
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_SCHEMA",
                    "object": f"connections[{cidx}]",
                    "detail": "connection entry must be a JSON object",
                }
            )
            continue
        src = conn.get("from")
        dst = conn.get("to")
        src_p = conn.get("from_port")
        dst_p = conn.get("to_port")
        if (
            not isinstance(src, str)
            or not isinstance(dst, str)
            or not isinstance(src_p, int)
            or isinstance(src_p, bool)
            or not isinstance(dst_p, int)
            or isinstance(dst_p, bool)
        ):
            findings.append(
                {
                    "severity": "error",
                    "code": "INVALID_SCHEMA",
                    "object": f"connections[{cidx}]",
                    "detail": "connection must have string from/to and integer from_port/to_port",
                }
            )
            continue

        edge_label = f"{src}:{src_p}->{dst}:{dst_p}"
        if src not in node_map:
            findings.append(
                {
                    "severity": "error",
                    "code": "MISSING_NODE_REF",
                    "object": edge_label,
                    "detail": f"source node {src!r} does not exist",
                }
            )
            continue
        if dst not in node_map:
            findings.append(
                {
                    "severity": "error",
                    "code": "MISSING_NODE_REF",
                    "object": edge_label,
                    "detail": f"destination node {dst!r} does not exist",
                }
            )
            continue

        connected_nodes.add(src)
        connected_nodes.add(dst)
        adj[src].append(dst)
        sources[dst].append(src)
        feeds[dst, dst_p] = src

        if (dst, dst_p) in used_inputs:
            findings.append(
                {
                    "severity": "error",
                    "code": "DUPLICATE_PORT_CONNECTION",
                    "object": edge_label,
                    "detail": f"input port {dst}:{dst_p} already has an incoming connection",
                }
            )
        used_inputs.add((dst, dst_p))

        if src_p < 0 or dst_p < 0:
            findings.append(
                {
                    "severity": "error",
                    "code": "PORT_OUT_OF_RANGE",
                    "object": edge_label,
                    "detail": "port index must be >= 0",
                }
            )
            continue

        src_nd = node_map[src]
        dst_nd = node_map[dst]
        _, src_outs = ports.get(src, (None, None))
        dst_ins, _ = ports.get(dst, (None, None))

        src_type: str | None = None
        dst_type: str | None = None
        if src_outs is not None:
            if src_p >= len(src_outs):
                findings.append(
                    {
                        "severity": "error",
                        "code": "PORT_OUT_OF_RANGE",
                        "object": edge_label,
                        "detail": f"source {src!r} ({src_nd.get('type')}) has {len(src_outs)} output port(s), got {src_p}",
                    }
                )
            else:
                src_type = src_outs[src_p]
        if dst_ins is not None:
            if dst_p >= len(dst_ins):
                findings.append(
                    {
                        "severity": "error",
                        "code": "PORT_OUT_OF_RANGE",
                        "object": edge_label,
                        "detail": f"destination {dst!r} ({dst_nd.get('type')}) has {len(dst_ins)} input port(s), got {dst_p}",
                    }
                )
            else:
                dst_type = dst_ins[dst_p]

        if src_type and dst_type and not _ports_compatible(src_type, dst_type):
            findings.append(
                {
                    "severity": "error",
                    "code": "INCOMPATIBLE_PORT_TYPE",
                    "object": edge_label,
                    "detail": f"cannot connect {src_type!r} output to {dst_type!r} input",
                }
            )

        if dst_nd.get("type") == "material":
            if dst_p == 0:
                albedo_connected.add(dst)
            elif dst_p == 1:
                metallic_connected.add(dst)
            elif dst_p == 4:
                normal_sources[dst].append(src)
            elif dst_p == 7:
                opacity_connected.add(dst)

    for cycle_nodes in _find_cycles(adj):
        findings.append(
            {
                "severity": "error",
                "code": "GRAPH_CYCLE",
                "object": ",".join(cycle_nodes[:5]),
                "detail": f"cycle detected involving nodes: {cycle_nodes}",
            }
        )

    # Quality & PBR sanity notes (SHIP_WITH_NOTES, never silently ignored).
    for mat in material_nodes:
        mname = str(mat.get("name", "Material"))
        if mat.get("type") != "material":
            findings.append({
                "severity": "note",
                "code": "NON_STATIC_ORM_MATERIAL",
                "object": mname,
                "detail": f"static ORM export does not support {mat['type']!r}",
            })
            continue
        params = mat.get("parameters") if isinstance(mat.get("parameters"), dict) else {}
        if mname not in albedo_connected:
            findings.append(
                {
                    "severity": "note",
                    "code": "UNWIRED_ALBEDO",
                    "object": mname,
                    "detail": "material node has no albedo_tex connected (uses solid albedo_color)",
                }
            )
            if mname in opacity_connected:
                findings.append(
                    {
                        "severity": "note",
                        "code": "OPACITY_WITHOUT_ALBEDO",
                        "object": mname,
                        "detail": "opacity_tex is packed into the albedo map, so it is ignored unless albedo_tex is connected",
                    }
                )
        # A missing scalar leaves a wired metallic texture intact, so only an explicit zero erases it.
        metallic_val = params.get("metallic", 1.0)
        if mname not in metallic_connected and isinstance(metallic_val, (int, float)) and not isinstance(metallic_val, bool):
            if 0.05 < metallic_val < 0.95:
                findings.append(
                    {
                        "severity": "note",
                        "code": "MID_METALLIC_SCALAR",
                        "object": mname,
                        "detail": f"scalar metallic={metallic_val} is mid-range; PBR conductors use ~1.0 and dielectrics ~0.0",
                    }
                )
        if mname in metallic_connected and metallic_val == 0.0:
            findings.append(
                {
                    "severity": "note",
                    "code": "ZERO_METALLIC_SCALAR_WITH_TEX",
                    "object": mname,
                    "detail": "metallic_tex is connected but scalar metallic=0.0 multiplies it to zero; set metallic=1.0",
                }
            )
        for src in normal_sources[mname]:
            snode = node_map.get(src, {})
            stype = str(snode.get("type", "")).lower()
            if stype not in ("shader", "graph", "switch", "reroute") and not any(
                h in stype for h in NORMAL_SOURCE_HINTS
            ):
                findings.append(
                    {
                        "severity": "note",
                        "code": "SUSPECT_NORMAL_SOURCE",
                        "object": src,
                        "detail": f"normal_tex is fed by node type {stype!r} (expected normal_map2 or normal blend)",
                    }
                )

    findings.extend(_height_noise_notes(node_map, sources, feeds))

    # Graph outputs and portals (linked by name, not by a connection) also use what they receive.
    live = _upstream(
        sources,
        {nm for nm, nd in node_map.items() if nd.get("type") == "portal" or nm == "gen_outputs"}
        | {str(m["name"]) for m in material_nodes},
    )
    for nm, nd in sorted(node_map.items()):
        ntype = str(nd.get("type", ""))
        if ntype in ("comment", "comment_line", "remote", "ios", "gen_inputs", "gen_outputs", "gen_parameters"):
            continue
        if ntype in MATERIAL_OUTPUT_TYPES:
            continue
        if nm not in connected_nodes:
            findings.append(
                {
                    "severity": "note",
                    "code": "ORPHAN_NODE",
                    "object": nm,
                    "detail": f"node {nm!r} ({ntype}) has no connections",
                }
            )
        elif material_nodes and nm not in live:
            findings.append(
                {
                    "severity": "note",
                    "code": "DEAD_BRANCH",
                    "object": nm,
                    "detail": f"node {nm!r} ({ntype}) is connected but does not reach any material output",
                }
            )

    return {
        "node_count": len(node_map),
        "connection_count": len(conns),
        "material_nodes": [str(m.get("name")) for m in material_nodes],
        "catalog_source": cat.source,
    }


def _finalize(findings: list[dict[str, str]], stats: dict[str, Any]) -> dict[str, Any]:
    errors = [f"{f['code']} [{f['object']}] {f['detail']}" for f in findings if f["severity"] == "error"]
    notes = [f"{f['code']} [{f['object']}] {f['detail']}" for f in findings if f["severity"] == "note"]
    verdict = "NO_SHIP" if errors else ("SHIP_WITH_NOTES" if notes else "SHIP")
    return {
        "verdict": verdict,
        "errors": errors,
        "notes": notes,
        "findings": findings,
        "stats": stats,
    }
