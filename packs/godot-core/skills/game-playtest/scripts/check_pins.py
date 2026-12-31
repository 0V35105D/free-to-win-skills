#!/usr/bin/env python3
"""Did a value the player loved move? Compares the pins in a brief's Keep list with the project's files.

Usage: python3 check_pins.py BRIEF.md [FILE_OR_FOLDER ...]      (default: the current folder)

A Keep line can end with the values behind it:
  ## Keep
  - the dash feels snappy *(user, 2026-01-10)* · pins: dash_speed 14, dash_time 0.12 s
  - the first slime · pins: enemies/slime.tres:speed 40
Write FILE:NAME when several files use one name. A unit after the number is ignored. 14 and 14.0 are equal.
Read as assignments: name = 14, name := 14, name: float = 14, "name": 14, in .gd .tres .tscn .cfg .godot
.json .js .ts .toml .yaml and .yml files. A scene that overrides a script's default counts as a place too.
Output: one JSON object. Verdict: FAIL when a pin moved, NOT ASSESSED when a pin was not found, is computed,
or there are no pins, else PASS. Exit codes: 0 PASS, 1 FAIL, 2 bad input, 3 NOT ASSESSED.
"""
import json
import os
import pathlib
import re
import sys
from decimal import Decimal

KINDS = {".gd", ".tres", ".tscn", ".cfg", ".godot", ".json", ".js", ".ts", ".toml", ".yaml", ".yml"}
SKIP = {"node_modules", "addons", "dist", "build"}
NUMBER = r"[-+]?(?:\d[\d_]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


def split(text):
    """Split at commas outside brackets, so Vector2(1, 2) stays whole."""
    parts, depth, cur = [], 0, ""
    for ch in text:
        depth += (ch in "([{") - (ch in ")]}")
        if ch == "," and depth <= 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    return [p.strip() for p in [*parts, cur] if p.strip()]


def read_pins(brief):
    section = re.search(r"^## +Keep\b[^\n]*\n(.*?)(?=^## |\Z)", brief, re.M | re.S)
    pins = []
    for line in re.findall(r"^- .*(?:\n(?![-#\n]).*)*", section.group(1) if section else "", re.M):
        line = re.sub(r"<!--.*?-->", "", " ".join(line.split()))
        what, found, tail = line.partition("pins:")
        for item in split(tail.replace("`", "")) if found else []:
            m = re.fullmatch(r"(?:(\S+):)?([A-Za-z_][\w./-]*?)\s+(.+)", item)
            if not m:
                raise ValueError(f"unreadable pin {item!r}: write name value")
            pins.append({"keep": what[2:].strip(" ·"), "file": m[1], "name": m[2], "want": m[3].strip()})
    return pins


def literal(text):
    """The leading constant of an assignment's right side: a Decimal or a string. None when it is computed."""
    text = text.strip()
    end = r"\s*(?=$|[,;}\])]|#|//)"
    if m := re.match(f"({NUMBER}){end}", text):
        return Decimal(m[1].replace("_", ""))
    if m := re.match(rf"&?([\"'])(.*?)\1{end}", text):
        return m[2]
    if m := re.match(rf"(true|false|[A-Z]\w*\([^()]*\)){end}", text):
        return re.sub(r"\s", "", m[1])
    return None


def wanted(text):
    if m := re.match(rf"({NUMBER})(?![\w.(])", text):  # "0.12 s": the unit is for people
        return Decimal(m[1].replace("_", ""))
    return re.sub(r"\s", "", text) if "(" in text else text.strip("\"'")


def places(name, files):
    rx = re.compile(rf"(?<!\w)[\"']?{re.escape(name)}[\"']?\s*(?::\s*[A-Za-z_][\w.\[\], ]*?\s*)?(?::=|=(?!=)|:(?!=))(?=(.*)$)")
    for path, text in files:
        for n, line in enumerate(text.splitlines(), 1):
            for m in rx.finditer(line):
                value = literal(m[1])
                if re.search(r"#|//|^\s*;", line[: m.start()]):
                    break  # a comment starts before it
                if value is None and line[: m.start()].endswith("."):
                    continue  # node.speed = something(): use, not configuration
                yield {"at": f"{path}:{n}", "value": value, "text": m[1].strip()[:60]}


def collect(roots):
    out = []
    for root in roots:
        if os.path.isfile(root):
            out.append(pathlib.Path(root))
        elif os.path.isdir(root):
            for folder, dirs, names in os.walk(root):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP)
                out += [pathlib.Path(folder, n) for n in sorted(names) if pathlib.Path(n).suffix in KINDS]
        else:
            raise ValueError(f"no such file or folder: {root}")
    return [(p.as_posix().removeprefix("./"), p.read_text(encoding="utf-8", errors="replace")) for p in out]


def judge(pin, files):
    scope = [f for f in files if not pin["file"] or f[0] == pin["file"] or f[0].endswith("/" + pin["file"])]
    want, found = wanted(pin["want"]), list(places(pin["name"], scope))
    moved = [f for f in found if f["value"] is not None and f["value"] != want]
    if moved:
        verdict = "FAIL"
    elif not found or any(f["value"] is None for f in found):
        verdict = "NOT ASSESSED"
    else:
        verdict = "PASS"
    show = [{"at": f["at"], "now": f["text"] if f["value"] is None else str(f["value"])} for f in moved or found]
    return {**{k: v for k, v in pin.items() if v}, "verdict": verdict, "found": show}


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    try:
        pins = read_pins(pathlib.Path(argv[0]).read_text(encoding="utf-8"))
        files = collect(argv[1:] or ["."])
    except (OSError, ValueError) as e:
        print(json.dumps({"error": f"bad input: {e}"}))
        return 2
    results = [judge(p, files) for p in pins]
    verdicts = {r["verdict"] for r in results} or {"NOT ASSESSED"}
    verdict = next(v for v in ("FAIL", "NOT ASSESSED", "PASS") if v in verdicts)
    out = {"verdict": verdict, "pins": len(pins), "files_read": len(files), "results": results}
    if not pins:
        out["detail"] = "the brief has no pins in a '## Keep' section"
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return {"PASS": 0, "FAIL": 1, "NOT ASSESSED": 3}[verdict]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
