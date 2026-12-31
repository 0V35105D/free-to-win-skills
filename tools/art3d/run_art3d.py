#!/usr/bin/env python3
"""Validate, render and export 3D assets with headless Blender 5.3. Class 0: local and free.

    run_art3d.py validate crate.blend --profile prop --report build/crate.json
    run_art3d.py render crate.blend --out build/qa
    run_art3d.py export crate.blend --profile prop --out build/crate.glb --report build/crate.export.json --godot godot
    run_art3d.py check-glb crate.glb --target godot

Exit codes: 0 SHIP, 10 SHIP_WITH_NOTES, 20 NO_SHIP, 3 Blender or its script crashed.
A missing, unreadable or mismatched JSON report is NO_SHIP whatever Blender's exit code says.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True

from glb_check import GlbError, inspect_glb  # noqa: E402

BLENDER_FLAGS = ("--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "3")
VERDICTS = {0: "SHIP", 10: "SHIP_WITH_NOTES", 20: "NO_SHIP"}
CRASH, NO_SHIP = 3, 20
SHEET_CELL = 256


def _blender(script: str, args: list[str], blender: str, timeout: float) -> tuple[int, str]:
    exe = shutil.which(blender)
    if not exe:
        return CRASH, f"Blender not found: {blender}"
    cmd = [exe, *BLENDER_FLAGS, "--python", str(HERE / script), "--", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return CRASH, f"Blender passed the {timeout:.0f} s timeout"
    return proc.returncode, (proc.stdout + proc.stderr)[-4000:]


def _finish(code: int, log: str, report: Path, source: Path) -> int:
    """Trust the verdict only when exit code, report and source hash agree."""
    if code not in VERDICTS:
        print(f"NO_SHIP (crash, Blender exit {code})\n{log}", file=sys.stderr)
        return CRASH
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
        verdict = data.get("verdict")
        # A render manifest has no verdict: pictures are evidence, not a pass.
        expected = None if "images" in data else VERDICTS[code]
        same_source = data["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError, AttributeError) as exc:
        print(f"NO_SHIP: no usable report at {report} ({exc})\n{log}", file=sys.stderr)
        return NO_SHIP
    if verdict != expected or not same_source:
        print(f"NO_SHIP: report says {verdict}, exit code says {VERDICTS[code]}, source match {same_source}", file=sys.stderr)
        return NO_SHIP
    for finding in data.get("validation", data).get("findings", []):
        print(f"  {finding['severity']:5} {finding['code']} [{finding['object'] or '-'}] {finding['detail']}")
    for kind in ("errors", "notes"):
        for text in data.get(kind, []):
            print(f"  {kind[:-1]:5} {text}")
    print(f"{verdict or 'RENDERED'} {report}")
    return code


def _contact_sheet(folder: Path) -> list[str]:
    """Tile every still into contact_sheet.png and return the names of blank frames."""
    from PIL import Image, ImageDraw

    path = folder / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    images = manifest["images"]
    passes = list(dict.fromkeys(i["pass"] for i in images))
    rows = [[i for i in images if i["pass"] == p] for p in passes]
    label = 18
    sheet = Image.new("RGB", (max(map(len, rows)) * SHEET_CELL, len(rows) * (SHEET_CELL + label)), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    blank = []
    for y, row in enumerate(rows):
        for x, item in enumerate(row):
            with Image.open(folder / item["file"]) as im:
                frame = im.convert("RGB")
            if all(low == high for low, high in frame.getextrema()):
                blank.append(item["file"])
            at = (x * SHEET_CELL, y * (SHEET_CELL + label))
            draw.text((at[0] + 4, at[1] + 3), f"{item['view']} {item['pass']}", fill=(220, 224, 230))
            sheet.paste(frame.resize((SHEET_CELL, SHEET_CELL)), (at[0], at[1] + label))
    sheet.save(folder / "contact_sheet.png")
    manifest["contact_sheet"] = "contact_sheet.png"
    manifest["blank_frames"] = blank
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return blank


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--blender", default=os.environ.get("BLENDER", "blender"))
    parser.add_argument("--timeout", type=float, default=900, help="seconds before Blender is killed")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("validate", "check meshes, UVs, materials, rigs and names; needs --profile and --report"),
        ("render", "Cycles CPU stills, contact sheet and manifest; needs --out DIR"),
        ("export", "validate, then write a GLB; needs --profile, --out and --report"),
    ):
        sub = commands.add_parser(name, help=text, description=f"{text}. Other options go to the Blender script unchanged.")
        sub.add_argument("source", type=Path)
        sub.add_argument("--out" if name == "render" else "--report", required=True, type=Path)
    glb = commands.add_parser("check-glb", help="reparse a GLB without Blender")
    glb.add_argument("source", type=Path)
    glb.add_argument("--target", choices=("godot", "web"), default="godot")
    args, extra = parser.parse_known_args(argv)

    if args.command == "check-glb":
        if extra:
            parser.error(f"unknown arguments: {extra}")
        try:
            print(json.dumps(inspect_glb(args.source, args.target), indent=2))
        except (GlbError, OSError) as exc:
            print(f"NO_SHIP: {exc}", file=sys.stderr)
            return NO_SHIP
        return 0

    source = args.source.resolve()
    if args.command == "render":
        folder = args.out.resolve()
        report = folder / "manifest.json"
        (folder / "contact_sheet.png").unlink(missing_ok=True)
        passed = ["--out", str(folder)]
    else:
        report = args.report.resolve()
        passed = ["--report", str(report)]
    if report == source:
        parser.error("the report would overwrite the source")
    report.unlink(missing_ok=True)  # a stale report must never stand in for this run
    script = {"validate": "blender_validate.py", "render": "blender_render_qa.py", "export": "blender_export_godot.py"}
    code, log = _blender(script[args.command], [str(source), *passed, *extra], args.blender, args.timeout)
    code = _finish(code, log, report, source)
    if args.command == "render" and code == 0:
        blank = _contact_sheet(report.parent)
        if blank:
            print(f"NO_SHIP: blank frames {blank}", file=sys.stderr)
            return NO_SHIP
    return code


if __name__ == "__main__":
    sys.exit(main())
