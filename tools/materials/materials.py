#!/usr/bin/env python3
"""Class-0 CLI for Material Maker procedural PBR graphs, bakes, QA, recipe pool, and tutorial video ingest.

Exit codes: 0 SHIP/OK, 10 SHIP_WITH_NOTES, 20 NO_SHIP, 3 backend crash, 1 error, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

from materials import (  # noqa: E402
    EXIT_BY_VERDICT,
    EXIT_CRASH,
    EXIT_ERROR,
    EXIT_NO_SHIP,
    EXIT_SHIP,
)
from materials import catalog as cat_mod  # noqa: E402
from materials import export as export_mod  # noqa: E402
from materials import graph as graph_mod  # noqa: E402
from materials import ingest as ingest_mod  # noqa: E402
from materials import mm_backend  # noqa: E402
from materials import pool as pool_mod  # noqa: E402
from materials import qa as qa_mod  # noqa: E402
from materials import validator as val_mod  # noqa: E402


def _emit(data: Any, use_json: bool) -> None:
    if use_json:
        print(json.dumps(data, indent=2))
        return
    if isinstance(data, dict):
        if "verdict" in data:
            print(f"{data['verdict']}")
            for err in data.get("errors", []):
                print(f"  error {err}")
            for note in data.get("notes", []):
                print(f"  note  {note}")
            for key in ("name", "target", "size", "output"):
                if key in data:
                    print(f"  {key}: {data[key]}")
            return
        print(json.dumps(data, indent=2))
        return
    print(json.dumps(data, indent=2))


def _pillow_errors() -> tuple[type[Exception], ...]:
    """Pillow's bomb error derives from Exception alone; look it up without importing the optional Pillow."""
    image = sys.modules.get("PIL.Image")
    return (image.DecompressionBombError,) if image else ()


def _parse_kv(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"Expected key=value, got {item!r}")
        k, v = item.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _source_meta(args: argparse.Namespace) -> dict[str, Any]:
    src: dict[str, Any] = {"kind": args.source_kind}
    for attr, key in (
        ("source_title", "title"),
        ("creator", "creator"),
        ("timestamp", "timestamp"),
        ("source_sha256", "source_sha256"),
        ("source_url", "url"),
    ):
        val = getattr(args, attr, None)
        if val:
            src[key] = val
    return src


def _add_source_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--source-kind", default="authored", choices=("authored", "video_tutorial", "field_note", "example"))
    p.add_argument("--source-title")
    p.add_argument("--creator")
    p.add_argument("--timestamp")
    p.add_argument("--source-sha256")
    p.add_argument("--source-url")


def _default_write_pool(pool_arg: str | None) -> Path:
    if pool_arg:
        return Path(pool_arg)
    return Path.cwd() / pool_mod.DEFAULT_PROJECT_POOL_REL


def _port(text: str) -> int | str:
    """Return a port index, or the port name if the text is not a number."""
    try:
        return int(text)
    except ValueError:
        return text.strip()


def _times(text: str) -> list[float]:
    try:
        return [float(part) for part in text.split(",")]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected seconds t1,t2,..., got {text!r}") from exc


def _crop(text: str) -> tuple[int, ...]:
    try:
        crop = tuple(int(part) for part in text.split(","))
    except ValueError:
        crop = ()
    if len(crop) != 4:
        raise argparse.ArgumentTypeError(f"expected integers x,y,w,h, got {text!r}")
    return crop


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output")
    sub = parser.add_subparsers(dest="group", required=True)

    # doctor
    sub.add_parser("doctor", help="Check Material Maker binary, shim, catalog, Pillow, ffmpeg, and Godot")

    # catalog
    p_cat = sub.add_parser("catalog", help="Query Material Maker node definitions and export targets")
    cat_sub = p_cat.add_subparsers(dest="cmd", required=True)
    cat_sub.add_parser("categories", help="List node categories")
    cat_sub.add_parser("targets", help="List Material Maker export targets")
    c_search = cat_sub.add_parser("search", help="Search nodes by name, category, or alias")
    c_search.add_argument("query", nargs="?", default="")
    c_search.add_argument("--category")
    c_search.add_argument("--limit", type=int, default=25)
    c_insp = cat_sub.add_parser("inspect", help="Inspect ports and parameters of one node type")
    c_insp.add_argument("node_type")

    # graph
    p_g = sub.add_parser("graph", help="Create, inspect, edit, layout, and validate .ptex graphs")
    g_sub = p_g.add_subparsers(dest="cmd", required=True)
    g_new = g_sub.add_parser("new", help="Create an empty .ptex graph with a Material node")
    g_new.add_argument("output", type=Path)
    g_new.add_argument("--label", default="material")
    g_new.add_argument("--size", type=int, default=10)
    g_info = g_sub.add_parser("info", help="Summarize nodes and PBR links in a .ptex")
    g_info.add_argument("ptex", type=Path)
    g_val = g_sub.add_parser("validate", help="Validate a .ptex against the node catalog")
    g_val.add_argument("ptex", type=Path)
    g_add = g_sub.add_parser("add-node", help="Add a node to a .ptex graph")
    g_add.add_argument("ptex", type=Path)
    g_add.add_argument("node_type")
    g_add.add_argument("--name")
    g_add.add_argument("--generic-size", type=int)
    g_add.add_argument("--seed", type=int, help="Random seed stored on the node as seed_int")
    g_add.add_argument("--set", dest="params", action="append", default=[], help="param=value")
    g_rm = g_sub.add_parser("remove-node", help="Remove a node and its edges")
    g_rm.add_argument("ptex", type=Path)
    g_rm.add_argument("name")
    g_set = g_sub.add_parser("set", help="Set node.param=value overrides")
    g_set.add_argument("ptex", type=Path)
    g_set.add_argument("overrides", nargs="+")
    g_conn = g_sub.add_parser("connect", help="Connect from_node:port to_node:port")
    g_conn.add_argument("ptex", type=Path)
    g_conn.add_argument("src", help="node or node:port (port index or name)")
    g_conn.add_argument("dst", help="node or node:port (port index or name)")
    g_disc = g_sub.add_parser("disconnect", help="Remove the link into one input port")
    g_disc.add_argument("ptex", type=Path)
    g_disc.add_argument("to_node")
    g_disc.add_argument("to_port", type=_port, help="Port index or name")
    g_disc.add_argument("--from-node", help="Only remove a link coming from this node")
    g_disc.add_argument("--from-port", type=_port, help="Output index or name on --from-node")
    g_apply = g_sub.add_parser("apply", help="Apply a JSON list of operations to a .ptex, all or nothing")
    g_apply.add_argument("ptex", type=Path)
    g_apply.add_argument("spec", help='JSON file with [...] or {"ops": [...]}, or - for stdin')
    g_wire = g_sub.add_parser("wire-pbr", help="Wire PBR channels onto the Material node")
    g_wire.add_argument("ptex", type=Path)
    g_wire.add_argument("links", nargs="+", help="channel=node[:port]")
    g_lay = g_sub.add_parser("layout", help="Auto-layout nodes topologically")
    g_lay.add_argument("ptex", type=Path)

    # recipe
    p_r = sub.add_parser("recipe", help="Browse, instantiate, add, or promote recipes in the two-layer pool")
    r_sub = p_r.add_subparsers(dest="cmd", required=True)
    r_list = r_sub.add_parser("list", help="List recipes across Suite + Project pools")
    r_list.add_argument("--query", default="")
    r_list.add_argument("--category")
    r_list.add_argument("--pool")
    r_show = r_sub.add_parser("show", help="Show metadata for one recipe")
    r_show.add_argument("recipe_id")
    r_show.add_argument("--pool")
    r_inst = r_sub.add_parser("instantiate", help="Copy a recipe to a .ptex with optional overrides")
    r_inst.add_argument("recipe_id")
    r_inst.add_argument("output", type=Path)
    r_inst.add_argument("--set", dest="overrides", action="append", default=[], help="node.param=value")
    r_inst.add_argument("--pool")
    r_add = r_sub.add_parser("add", help="Add a validated .ptex recipe to a pool (Project Pool by default)")
    r_add.add_argument("recipe_id")
    r_add.add_argument("ptex", type=Path)
    r_add.add_argument("--title", required=True)
    r_add.add_argument("--category", required=True)
    r_add.add_argument("--description", required=True)
    r_add.add_argument("--tag", dest="tags", action="append", default=[])
    r_add.add_argument("--tweak", dest="tweaks", action="append", default=[])
    r_add.add_argument("--provenance", default="validated_only", choices=("real_run", "validated_only"))
    r_add.add_argument("--pool", help="Pool directory (defaults to art/materials/pool)")
    r_add.add_argument("--suite", action="store_true", help="Write to suite recipe pool inside free-to-win-skills")
    r_add.add_argument("--overwrite", action="store_true")
    _add_source_args(r_add)
    r_prom = r_sub.add_parser("promote", help="Promote a recipe from a Project Pool into the Suite Pool")
    r_prom.add_argument("recipe_id")
    r_prom.add_argument("--from-pool", required=True)
    r_prom.add_argument("--overwrite", action="store_true")

    # tips
    p_t = sub.add_parser("tips", help="Browse, add, or promote Material Maker tips")
    t_sub = p_t.add_subparsers(dest="cmd", required=True)
    t_list = t_sub.add_parser("list", help="List tips across Suite + Project pools")
    t_list.add_argument("--query", default="")
    t_list.add_argument("--category")
    t_list.add_argument("--pool")
    t_add = t_sub.add_parser("add", help="Add a tip to a pool (Project Pool by default)")
    t_add.add_argument("tip_id")
    t_add.add_argument("--category", required=True)
    t_add.add_argument("--text", required=True)
    t_add.add_argument("--tag", dest="tags", action="append", default=[])
    t_add.add_argument("--pool")
    t_add.add_argument("--suite", action="store_true")
    t_add.add_argument("--overwrite", action="store_true")
    _add_source_args(t_add)
    t_prom = t_sub.add_parser("promote", help="Promote a tip from a Project Pool into the Suite Pool")
    t_prom.add_argument("tip_id")
    t_prom.add_argument("--from-pool", required=True)
    t_prom.add_argument("--overwrite", action="store_true")

    # bake
    p_b = sub.add_parser("bake", help="Validate and GPU-bake a .ptex to Godot 4.8, Three.js Web, or Blender")
    p_b.add_argument("ptex", type=Path)
    p_b.add_argument("--out", required=True, type=Path)
    p_b.add_argument("--target", default="godot", choices=("godot", "web", "blender", "all"))
    p_b.add_argument("--size", type=int, default=1024)
    p_b.add_argument("--name")
    p_b.add_argument("--res-prefix", help="Godot res:// prefix for .tres texture paths")
    p_b.add_argument("--report", type=Path)
    p_b.add_argument("--godot", help="Godot 4.8 binary to verify the generated .tres loads cleanly")
    p_b.add_argument("--qa", action="store_true", help="Generate contact_sheet.png and tile_2x2.png")
    p_b.add_argument("--webp", action="store_true", help="Emit WebP textures for the web target (requires Pillow)")
    p_b.add_argument("--timeout", type=float, default=60.0)

    # qa
    p_q = sub.add_parser("qa", help="Generate QA sheets or verify an export_report.json")
    q_sub = p_q.add_subparsers(dest="cmd", required=True)
    q_sheet = q_sub.add_parser("sheet", help="Build contact_sheet.png and tile_2x2.png from exported maps")
    q_sheet.add_argument("maps_dir", type=Path)
    q_sheet.add_argument("--out", required=True, type=Path)
    q_sheet.add_argument("--prefix")
    q_cmp = q_sub.add_parser("compare", help="Render a before/after sheet of two bakes with a lit preview")
    q_cmp.add_argument("before_dir", type=Path)
    q_cmp.add_argument("after_dir", type=Path)
    q_cmp.add_argument("--out", required=True, type=Path, help="Output PNG")
    q_cmp.add_argument("--before-label", default="BEFORE")
    q_cmp.add_argument("--after-label", default="AFTER")
    q_cmp.add_argument("--tile", type=int, default=qa_mod.CELL_SIZE, help="Tile size in pixels")
    q_chk = q_sub.add_parser("check-report", help="Verify report hashes, PNG headers, and source SHA-256")
    q_chk.add_argument("report", type=Path)
    q_chk.add_argument("--source", type=Path)

    # ingest
    p_i = sub.add_parser("ingest", help="Extract keyframes/transcripts from local tutorial videos and sync tips")
    i_sub = p_i.add_subparsers(dest="cmd", required=True)
    i_ext = i_sub.add_parser("extract", help="Extract overview sheet, scene keyframes, and transcript from local video")
    i_ext.add_argument("video")
    i_ext.add_argument("--out", required=True, type=Path)
    i_ext.add_argument("--transcript")
    i_ext.add_argument("--every", type=float, default=10.0)
    i_ext.add_argument("--scene-thresh", type=float, default=0.12)
    i_ext.add_argument("--min-gap", type=float, default=4.0)
    i_ext.add_argument("--max-frames", type=int, default=32)
    i_ext.add_argument("--width", type=int, default=1280)
    i_ext.add_argument("--progress", action="store_true", help="Log each stage to stderr")
    i_fr = i_sub.add_parser("frame", help="Extract a single high/native-res frame at a timestamp")
    i_fr.add_argument("video")
    i_fr.add_argument("--at", type=float, required=True)
    i_fr.add_argument("--out", required=True, type=Path)
    i_fr.add_argument("--width", type=int)
    i_frs = i_sub.add_parser("frames", help="Extract frames at several timestamps, optionally cropped and in a montage")
    i_frs.add_argument("video")
    i_frs.add_argument("--at", type=_times, action="extend", required=True, help="Seconds: t1,t2,... (repeatable)")
    i_frs.add_argument("--out", required=True, type=Path)
    i_frs.add_argument("--width", type=int)
    i_frs.add_argument("--crop", type=_crop, help="x,y,w,h in source pixels")
    i_frs.add_argument("--montage", action="store_true", help="Also write a labeled montage.png")
    i_frs.add_argument("--cols", type=int, default=2, help="Montage columns")
    i_frs.add_argument("--probe-timeout", type=float, default=ingest_mod.PROBE_TIMEOUT)
    i_frs.add_argument("--ffmpeg-timeout", type=float, default=ingest_mod.FFMPEG_TIMEOUT)
    i_win = i_sub.add_parser("window", help="Extract sequential frames across [start, end]")
    i_win.add_argument("video")
    i_win.add_argument("--start", type=float, required=True)
    i_win.add_argument("--end", type=float, required=True)
    i_win.add_argument("--every", type=float, default=1.0)
    i_win.add_argument("--out", required=True, type=Path)
    i_win.add_argument("--width", type=int)
    i_win.add_argument("--max-frames", type=int, default=24)
    i_sub.add_parser("sync-docs", help="Render Suite Pool tips.json into game-materials/references/tips.md")

    return parser


def _split_port(spec: str) -> tuple[str, int | str]:
    if ":" in spec:
        nm, p_s = spec.rsplit(":", 1)
        return nm.strip(), _port(p_s)
    return spec.strip(), 0


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Allow --json either before or after subcommands (e.g. `materials.py doctor --json`).
    use_json_flag = False
    cleaned_argv: list[str] = []
    for index, tok in enumerate(raw_argv):
        if tok == "--":
            cleaned_argv.extend(raw_argv[index:])
            break
        if tok == "--json":
            use_json_flag = True
        else:
            cleaned_argv.append(tok)
    args = build_parser().parse_args(cleaned_argv)
    use_json = bool(args.json or use_json_flag)
    try:
        if args.group == "doctor":
            _emit(mm_backend.doctor(), True if use_json else True)
            return EXIT_SHIP

        if args.group == "catalog":
            cat = cat_mod.Catalog()
            if args.cmd == "categories":
                _emit(cat.categories(), use_json)
            elif args.cmd == "targets":
                _emit(cat.export_targets(), use_json)
            elif args.cmd == "search":
                hits = cat.search(args.query, category=args.category, limit=args.limit)
                if use_json:
                    fields = ("type", "kind", "category", "shortdesc", "legacy", "superseded_by")
                    rows = [n.to_dict() for n in hits]
                    _emit([{key: row[key] for key in fields} for row in rows], use_json)
                    return EXIT_SHIP
                for n in hits:
                    successor = f" -> {n.superseded_by}" if n.superseded_by else ""
                    marker = f"  (legacy{successor})" if n.legacy else ""
                    print(f"{n.node_type}  [{n.category or n.kind}]  {n.shortdesc}{marker}")
            elif args.cmd == "inspect":
                nd = cat.inspect(args.node_type)
                if nd is None:
                    error = f"unknown node type {args.node_type!r}"
                    suggestions = cat.suggest(args.node_type)
                    if use_json:
                        print(json.dumps({"error": error, "suggestions": suggestions}), file=sys.stderr)
                    else:
                        print(f"ERROR: {error}", file=sys.stderr)
                        if suggestions:
                            print(f"Did you mean: {', '.join(suggestions)}", file=sys.stderr)
                    return EXIT_ERROR
                _emit(nd.to_dict(), use_json)
            return EXIT_SHIP

        if args.group == "graph":
            cat = cat_mod.Catalog()
            if args.cmd == "new":
                doc = graph_mod.create_empty(label=args.label, size=args.size)
                dest = graph_mod.save_ptex(doc, args.output)
                _emit({"output": str(dest), "summary": graph_mod.summarize(doc)}, use_json)
                return EXIT_SHIP
            if args.cmd == "validate":
                doc = graph_mod.load_ptex(args.ptex, strict_shapes=False)
                res = val_mod.validate_ptex(doc, cat)
                _emit(res, use_json)
                return EXIT_BY_VERDICT[res["verdict"]]
            doc = graph_mod.load_ptex(args.ptex)
            if args.cmd == "info":
                _emit(graph_mod.summarize(doc), use_json)
                return EXIT_SHIP
            if args.cmd == "add-node":
                params = _parse_kv(args.params)
                nd = graph_mod.add_node(
                    doc,
                    args.node_type,
                    name=args.name,
                    params=params,
                    catalog=cat,
                    generic_size=args.generic_size,
                    seed=args.seed,
                )
                graph_mod.save_ptex(doc, args.ptex)
                _emit({"added": nd["name"], "type": nd["type"]}, use_json)
                return EXIT_SHIP
            if args.cmd == "remove-node":
                graph_mod.remove_node(doc, args.name)
                graph_mod.save_ptex(doc, args.ptex)
                _emit({"removed": args.name}, use_json)
                return EXIT_SHIP
            if args.cmd == "set":
                applied = graph_mod.apply_overrides(doc, args.overrides, catalog=cat)
                graph_mod.save_ptex(doc, args.ptex)
                _emit({"applied": applied}, use_json)
                return EXIT_SHIP
            if args.cmd == "connect":
                sn, sp = _split_port(args.src)
                dn, dp = _split_port(args.dst)
                edge = graph_mod.connect(doc, sn, sp, dn, dp, catalog=cat)
                graph_mod.save_ptex(doc, args.ptex)
                _emit(edge, use_json)
                return EXIT_SHIP
            if args.cmd == "disconnect":
                # apply_ops resolves port names and fails if no link matches.
                op = {"op": "disconnect", "to": args.to_node, "to_port": args.to_port}
                if args.from_node is not None:
                    op["from"] = args.from_node
                if args.from_port is not None:
                    op["from_port"] = args.from_port
                res = graph_mod.apply_ops(doc, [op], cat)["ops"][0]
                graph_mod.save_ptex(doc, args.ptex)
                _emit(res, use_json)
                return EXIT_SHIP
            if args.cmd == "apply":
                spec = json.loads(sys.stdin.read() if args.spec == "-" else Path(args.spec).read_text(encoding="utf-8"))
                res = graph_mod.apply_ops(doc, spec.get("ops") if isinstance(spec, dict) else spec, cat)
                graph_mod.save_ptex(doc, args.ptex)
                _emit(res, use_json)
                return EXIT_SHIP
            if args.cmd == "wire-pbr":
                edges = graph_mod.wire_pbr(doc, _parse_kv(args.links), catalog=cat)
                graph_mod.save_ptex(doc, args.ptex)
                _emit({"wired": edges}, use_json)
                return EXIT_SHIP
            if args.cmd == "layout":
                graph_mod.auto_layout(doc)
                graph_mod.save_ptex(doc, args.ptex)
                _emit({"laid_out": len(doc.get("nodes", []))}, use_json)
                return EXIT_SHIP

        if args.group == "recipe":
            if args.cmd == "list":
                _emit(pool_mod.list_recipes(query=args.query, category=args.category, project_pool=args.pool), use_json)
            elif args.cmd == "show":
                _emit(pool_mod.get_recipe(args.recipe_id, project_pool=args.pool), use_json)
            elif args.cmd == "instantiate":
                try:
                    res = pool_mod.instantiate_recipe(
                        args.recipe_id, args.output, overrides=args.overrides, project_pool=args.pool
                    )
                except pool_mod.PoolError as exc:
                    # The pool raises on NO_SHIP before writing the graph or returning validation.
                    if not str(exc).startswith(f"Instantiated recipe {args.recipe_id!r} failed validation:"):
                        raise
                    _emit({"verdict": "NO_SHIP", "errors": [str(exc)]}, use_json)
                    return EXIT_BY_VERDICT["NO_SHIP"]
                _emit(res, use_json)
                return EXIT_BY_VERDICT[res["validation"]["verdict"]]
            elif args.cmd == "add":
                dest_pool = pool_mod.SUITE_POOL_DIR if args.suite else _default_write_pool(args.pool)
                entry = pool_mod.add_recipe(
                    args.recipe_id,
                    args.ptex,
                    pool_dir=dest_pool,
                    title=args.title,
                    category=args.category,
                    description=args.description,
                    tags=args.tags,
                    tweakable_params=args.tweaks,
                    provenance=args.provenance,
                    source=_source_meta(args),
                    overwrite=args.overwrite,
                )
                _emit(entry, use_json)
            elif args.cmd == "promote":
                entry = pool_mod.promote("recipe", args.recipe_id, from_pool=args.from_pool, overwrite=args.overwrite)
                _emit(entry, use_json)
            return EXIT_SHIP

        if args.group == "tips":
            if args.cmd == "list":
                _emit(pool_mod.list_tips(query=args.query, category=args.category, project_pool=args.pool), use_json)
            elif args.cmd == "add":
                dest_pool = pool_mod.SUITE_POOL_DIR if args.suite else _default_write_pool(args.pool)
                entry = pool_mod.add_tip(
                    args.tip_id,
                    pool_dir=dest_pool,
                    category=args.category,
                    tip_text=args.text,
                    tags=args.tags,
                    source=_source_meta(args),
                    overwrite=args.overwrite,
                )
                if args.suite:
                    pool_mod.sync_tips_md()
                _emit(entry, use_json)
            elif args.cmd == "promote":
                entry = pool_mod.promote("tip", args.tip_id, from_pool=args.from_pool, overwrite=args.overwrite)
                _emit(entry, use_json)
            return EXIT_SHIP

        if args.group == "bake":
            report = export_mod.bake_material(
                args.ptex,
                args.out,
                target=args.target,
                size=args.size,
                name=args.name,
                res_prefix=args.res_prefix,
                report_path=args.report,
                godot_bin=args.godot,
                run_qa=args.qa,
                webp=args.webp,
                timeout=args.timeout,
            )
            _emit(report, use_json)
            return EXIT_BY_VERDICT.get(report["verdict"], EXIT_NO_SHIP)

        if args.group == "qa":
            if args.cmd == "sheet":
                res = qa_mod.generate_qa_from_dir(args.maps_dir, args.out, prefix=args.prefix)
                _emit(res, use_json)
                return EXIT_SHIP
            if args.cmd == "compare":
                res = qa_mod.compare_qa(
                    args.before_dir,
                    args.after_dir,
                    args.out,
                    labels=(args.before_label, args.after_label),
                    tile=args.tile,
                )
                _emit(res, use_json)
                return EXIT_SHIP
            res = qa_mod.check_report(args.report, source_ptex=args.source)
            _emit(res, use_json)
            return EXIT_BY_VERDICT.get(res["verdict"], EXIT_NO_SHIP)

        if args.group == "ingest":
            if args.cmd == "extract":
                res = ingest_mod.extract_video(
                    args.video,
                    args.out,
                    transcript_path=args.transcript,
                    every=args.every,
                    scene_thresh=args.scene_thresh,
                    min_gap=args.min_gap,
                    max_frames=args.max_frames,
                    width=args.width,
                    progress=args.progress,
                )
                _emit(res, use_json)
            elif args.cmd == "frame":
                res = ingest_mod.extract_frame(args.video, args.at, args.out, width=args.width)
                _emit(res, use_json)
            elif args.cmd == "window":
                res = ingest_mod.extract_window_report(
                    args.video,
                    args.start,
                    args.end,
                    args.every,
                    args.out,
                    width=args.width,
                    max_frames=args.max_frames,
                )
                if res["truncated"]:
                    print(
                        f"WARNING: window truncated to {res['extracted_count']} of {res['requested_count']} frames "
                        f"(last at {res['last_time']:g}s); raise --max-frames or --every, or split the window",
                        file=sys.stderr,
                    )
                _emit(res, use_json)
            elif args.cmd == "frames":
                res = ingest_mod.extract_frames(
                    args.video,
                    args.at,
                    args.out,
                    width=args.width,
                    crop=args.crop,
                    montage=args.montage,
                    cols=args.cols,
                    probe_timeout=args.probe_timeout,
                    ffmpeg_timeout=args.ffmpeg_timeout,
                )
                _emit(res, use_json)
            elif args.cmd == "sync-docs":
                dest = pool_mod.sync_tips_md()
                _emit({"synced": str(dest)}, use_json)
            return EXIT_SHIP

    except mm_backend.BackendError as exc:
        print(f"CRASH: {exc}", file=sys.stderr)
        return EXIT_CRASH
    except (
        ImportError, subprocess.TimeoutExpired, ValueError, KeyError, OSError, RuntimeError, *_pillow_errors()
    ) as exc:
        message = f"Command timed out after {exc.timeout}s" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        error = f"{type(exc).__name__}: {message}"
        print(json.dumps({"error": error}) if use_json else error, file=sys.stderr)
        return EXIT_ERROR
    return EXIT_SHIP


if __name__ == "__main__":
    raise SystemExit(main())
