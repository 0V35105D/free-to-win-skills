#!/usr/bin/env python3
"""Offline 2D art pipeline. Every command writes one new folder (--out) and prints one JSON line.

Exit codes: 0 published, 1 bad input, 2 usage, 4 a quality check failed. Only 0 changes the disk.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

if __package__ in (None, ""):
    sys.path[0] = str(Path(__file__).resolve().parent.parent)
    __package__ = "art2d"
    import art2d  # noqa: F401  (makes the relative imports below work when run as a script)

from .core.io import InputError, json_text, load_frames, load_rgba, png_bytes, read_bytes, read_json, sha256_bytes
from .core.publish import EXIT_ERROR, Result, publish, status_of
from .core.schema import validate


def _ints(count: int):
    def parse(value: str) -> list[int]:
        parts = value.split(",")
        if len(parts) != count:
            raise argparse.ArgumentTypeError(f"needs {count} whole numbers separated by commas")
        try:
            return [int(part) for part in parts]
        except ValueError:
            raise argparse.ArgumentTypeError(f"{value!r} is not {count} whole numbers") from None
    return parse


def _loop_clips(name: str, frames: int, duration: int, loop: str) -> dict:
    return {name: {"frames": list(range(frames)), "durationsMs": [duration] * frames, "loop": loop, "events": []}}


def cmd_draw(args: argparse.Namespace) -> Result:
    from .codeart import autotile, pixelspec
    from .core.atlas import pack
    if args.spec.suffix.lower() == ".svg":
        from .codeart.svg import render_svg
        try:
            source = read_bytes(args.spec).decode("utf-8")
        except UnicodeDecodeError:
            raise InputError(f"{args.spec} is not UTF-8") from None
        return Result({"sprite.png": png_bytes(render_svg(source, args.width))})
    spec = read_json(args.spec)
    if spec.get("schema") == "art2d.autotile.v1":
        return Result(*autotile.build(spec, args.spec.parent))
    drawing = pixelspec.render(spec, args.variant)
    clips = {name: {"frames": clip.frames, "durationsMs": clip.durations, "loop": clip.loop, "events": clip.events}
             for name, clip in drawing.clips.items()}
    files = pack(drawing.name, drawing.frame_names, drawing.frames, drawing.anchor, clips, "nearest")
    files |= {f"frames/{i:03d}-{name}.png": png_bytes(frame)
              for i, (name, frame) in enumerate(zip(drawing.frame_names, drawing.frames))}
    return Result(files, [], {"name": drawing.name, "frames": len(drawing.frames), "clips": sorted(clips)})


def cmd_matte(args: argparse.Namespace) -> Result:
    from .core.io import frame_files
    from .matte.key import matte
    paths = frame_files(args.input) if args.input.is_dir() else [args.input]
    result = Result({}, [], {"images": len(paths)})
    for path in paths:
        out, checks, info = matte(load_rgba(path), key=args.key, quality=args.quality, sampling=args.sampling,
                                  protect=args.protect, keep_enclosed=args.keep_enclosed)
        result.files[f"{path.stem}.png"] = png_bytes(out)
        result.checks += [{**item, "id": f"{path.stem}:{item['id']}"} for item in checks]
        result.summary |= {"key": info["key"], "quality": info["quality"]}
    return result


def cmd_snap(args: argparse.Namespace) -> Result:
    from .core.colour import parse_hex_list
    from .pixelgrid.snap import snap
    palette = None
    if args.palette:
        listed = read_json(args.palette).get("colours")
        if not isinstance(listed, list) or not listed:
            raise InputError(f"{args.palette} needs a colours list of #rrggbb")
        palette = parse_hex_list(listed)
    sprite, checks, info = snap(load_rgba(args.input), key=args.key, cell=args.cell, colours=args.colours,
                                palette=palette, min_purity=args.min_purity, min_grid=args.min_grid)
    files = {"sprite.png": png_bytes(sprite),
             "palette.json": json_text({"schema": "art2d.palette.v1", "colours": info.get("palette", [])})}
    return Result(files, checks, info)


def cmd_qc(args: argparse.Namespace) -> Result:
    from .sheet.qc import frame_checks, split_sheet
    checks = []
    if args.sheet:
        if not args.grid:
            raise InputError("--sheet needs --grid COLS,ROWS")
        cols, rows = args.grid
        frames, checks = split_sheet(load_rgba(args.sheet), rows, cols)
    else:
        frames = load_frames(args.frames)[1]
    more, numbers = frame_checks(frames, cycle=args.cycle, allow_duplicates=args.allow_duplicates)
    checks += more
    doc = {"schema": "art2d.sheet_qc.v1", **({"grid": args.grid} if args.sheet else {}), "frames": len(frames),
           "frameSize": [frames.shape[2], frames.shape[1]], **numbers, "checks": checks}
    files = {"sheet-qc.json": json_text(validate(doc, "sheet_qc.v1"))}
    files |= {f"frames/{i:03d}.png": png_bytes(frame) for i, frame in enumerate(frames)}
    return Result(files, checks, {"frames": len(frames), "seams": numbers["seams"]})


def cmd_register(args: argparse.Namespace) -> Result:
    from .motion import register
    if args.step == "prepare":
        master = load_rgba(args.master)
        anchor = args.anchor or [master.shape[1] / 2, master.shape[0]]
        files = register.prepare(master, args.name, anchor, args.canvas, key=args.key, sampling=args.sampling)
        return Result(files, [], {"name": args.name, "job": "job.json"})
    return Result(*register.register(args.job, args.frames, lock=args.lock, pad=args.pad))


def cmd_loop(args: argparse.Namespace) -> Result:
    from .core.atlas import pack
    from .motion.loop import gait_loop
    names, frames = load_frames(args.frames)
    checks, found, loop = [], {}, args.whole or "cycle"
    picked = list(range(len(frames)))
    if not args.whole:
        picked, checks, found = gait_loop(frames, args.shortest)
        if status_of(checks) == "fail":
            return Result({}, checks, found)
    anchor = args.anchor or [frames.shape[2] / 2, frames.shape[1]]
    clips = _loop_clips(args.name, len(picked), args.duration, loop)
    files = pack(args.name, [names[i] for i in picked], frames[picked], anchor, clips, args.sampling)
    return Result(files, checks, {"name": args.name, "source": [names[i] for i in picked], **found})


def cmd_locality(args: argparse.Namespace) -> Result:
    from .sheet.locality import diff_image, edit_locality
    before, after = load_rgba(args.before), load_rgba(args.after)
    checks, changed = edit_locality(before, after, edit=args.edit_box, protect=args.protect_box, exact=args.exact,
                                    threshold=args.threshold)
    doc = {"schema": "art2d.edit_locality.v1", "before": sha256_bytes(read_bytes(args.before)),
           "after": sha256_bytes(read_bytes(args.after)), "size": [before.shape[1], before.shape[0]],
           "exact": args.exact, "edit": args.edit_box, "protect": args.protect_box, "changedPx": int(changed.sum()),
           "checks": checks}
    files = {"edit-locality.json": json_text(validate(doc, "edit_locality.v1")),
             "diff.png": png_bytes(diff_image(after, changed))}
    return Result(files, checks, {"changedPx": int(changed.sum())})


def cmd_team_mask(args: argparse.Namespace) -> Result:
    from .sheet.team import team_mask
    base, mask, checks, info = team_mask(load_rgba(args.input), args.accent, hue_tolerance=args.hue_tolerance)
    return Result({"base.png": png_bytes(base), "mask.png": png_bytes(mask)}, checks, info)


def cmd_map(args: argparse.Namespace) -> Result:
    if args.step == "layout":
        from .mapping.layout import validate_layout
        doc = read_json(args.layout)
        checks, info = validate_layout(doc)
        return Result({"layout-report.json": json_text({"schema": "art2d.layout_report.v1", **info})}, checks, info)
    from .mapping.bundle import load_bundle
    from .mapping.nav import prove
    doc, checks = prove(load_bundle(args.bundle))
    return Result({"nav-grid.json": json_text(validate(doc, "nav_grid.v1"))}, checks,
                  {"map": doc["map"], "targets": len(doc["targets"])})


def cmd_export(args: argparse.Namespace) -> Result:
    from .core.atlas import load_animation
    if args.engine == "web":
        from .export.web import export_web
        return Result(export_web(load_animation(args.animation)))
    from .export.godot import export_animation, export_map
    if not (args.animation or args.map):
        raise InputError("give --animation, --map or both")
    files: dict[str, bytes | str] = {}
    if args.animation:
        files |= export_animation(load_animation(args.animation), args.filter)
    if args.map:
        from .mapping.bundle import load_bundle
        made = export_map(load_bundle(args.map), args.filter or "nearest")
        if files.keys() & made.keys():
            raise InputError("the animation and the map have the same name")
        files |= made
    return Result(files)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="art2d", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(group, name: str, run, help_text: str) -> argparse.ArgumentParser:
        sub = group.add_parser(name, help=help_text, description=help_text)
        sub.add_argument("--out", type=Path, required=True, help="new folder for the result")
        sub.add_argument("--force", action="store_true", help="replace a folder art2d published before")
        sub.set_defaults(run=run)
        return sub

    p = add(commands, "draw", cmd_draw, "draw a PixelSpec, an autotile spec or a self-contained SVG")
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--variant", help="PixelSpec palette variant")
    p.add_argument("--width", type=int, default=256, help="SVG output width in px (default 256)")

    p = add(commands, "matte", cmd_matte, "remove a flat magenta, green or blue backdrop")
    p.add_argument("--input", type=Path, required=True, help="an image, or a folder of .png frames")
    p.add_argument("--key", default="auto", help="auto, magenta, green, blue or #rrggbb")
    p.add_argument("--quality", choices=("auto", "hard", "soft"), default="auto")
    p.add_argument("--sampling", choices=("nearest", "linear"), default="linear", help="nearest for pixel art")
    p.add_argument("--protect", action="append", default=[], metavar="#rrggbb", help="design colour to keep")
    p.add_argument("--keep-enclosed", action="store_true", help="keep key colour that does not reach the border")

    p = add(commands, "snap", cmd_snap, "recover the 1x sprite of enlarged pixel art")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--key", default="auto")
    p.add_argument("--cell", type=float, help="known cell size in px")
    p.add_argument("--colours", type=int, default=32)
    p.add_argument("--palette", type=Path, help="palette.json to lock the colours to")
    p.add_argument("--min-purity", type=float, default=0.85)
    p.add_argument("--min-grid", type=float, default=0.4)

    p = add(commands, "qc", cmd_qc, "check a sprite sheet or a folder of frames")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--sheet", type=Path)
    source.add_argument("--frames", type=Path)
    p.add_argument("--grid", type=_ints(2), metavar="COLS,ROWS")
    p.add_argument("--cycle", action="store_true", help="the frames are one loop; check its join")
    p.add_argument("--allow-duplicates", action="store_true")

    steps = commands.add_parser("register", help="fix a master on a clip canvas, or map a clip back onto it") \
        .add_subparsers(dest="step", required=True)
    p = add(steps, "prepare", cmd_register, "pin a master and record where it sits on the clip canvas")
    p.add_argument("--master", type=Path, required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--canvas", type=_ints(2), required=True, metavar="W,H")
    p.add_argument("--anchor", type=_ints(2), metavar="X,Y", help="default: bottom centre")
    p.add_argument("--key", default="#ff00ff", metavar="#rrggbb")
    p.add_argument("--sampling", choices=("nearest", "linear"), default="linear")
    p = add(steps, "apply", cmd_register, "map keyed frames back with the one recorded transform")
    p.add_argument("--job", type=Path, required=True)
    p.add_argument("--frames", type=Path, required=True)
    p.add_argument("--lock", action="append", choices=("feet", "x"), default=[],
                   help="pin the foot line or centre per frame; never lock feet on a jump")
    p.add_argument("--pad", type=_ints(4), default=[0, 0, 0, 0], metavar="L,T,R,B")

    p = add(commands, "loop", cmd_loop, "find one gait cycle in frames and pack it as an animation")
    p.add_argument("--frames", type=Path, required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--duration", type=int, default=100, metavar="MS", help="per frame (default 100)")
    p.add_argument("--shortest", type=int, default=4, help="shortest cycle to accept, in frames")
    p.add_argument("--whole", choices=("once", "cycle", "pingpong"), help="pack every frame instead of searching")
    p.add_argument("--anchor", type=_ints(2), metavar="X,Y")
    p.add_argument("--sampling", choices=("nearest", "linear"), default="nearest")

    p = add(commands, "locality", cmd_locality, "prove that an edit changed only the allowed pixels (RGBA)")
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    p.add_argument("--edit-box", type=_ints(4), action="append", default=[], metavar="X0,Y0,X1,Y1")
    p.add_argument("--protect-box", type=_ints(4), action="append", default=[], metavar="X0,Y0,X1,Y1")
    p.add_argument("--exact", action="store_true", help="any changed byte counts")
    p.add_argument("--threshold", type=float, default=12.0)

    p = add(commands, "team-mask", cmd_team_mask, "turn an accent colour into grey plus a tint mask")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--accent", required=True, metavar="#rrggbb")
    p.add_argument("--hue-tolerance", type=float, default=20.0, metavar="DEGREES")

    steps = commands.add_parser("map", help="prove a map or a side-view level can be played") \
        .add_subparsers(dest="step", required=True)
    p = add(steps, "nav", cmd_map, "prove every target and portal can be reached from the spawns")
    p.add_argument("--bundle", type=Path, required=True)
    p = add(steps, "layout", cmd_map, "check side-view gaps, steps and exits against the jump")
    p.add_argument("--layout", type=Path, required=True)

    steps = commands.add_parser("export", help="write engine files").add_subparsers(dest="engine", required=True)
    p = add(steps, "godot", cmd_export, "Godot 4.8 SpriteFrames, TileSet and TileMapLayer scene")
    p.add_argument("--animation", type=Path)
    p.add_argument("--map", type=Path)
    p.add_argument("--filter", choices=("nearest", "linear", "inherit"), help="texture filter")
    p = add(steps, "web", cmd_export, "Canvas and Three.js atlas metadata")
    p.add_argument("--animation", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command = " ".join(filter(None, (args.command, getattr(args, "step", None), getattr(args, "engine", None))))
    try:
        return publish(args.run(args), args.out, command, args.force)
    except (InputError, OSError) as err:
        print(json.dumps({"command": command, "status": "error", "error": str(err)}))
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
