#!/usr/bin/env python3
"""Scaffold a standalone Vite + TypeScript quick prototype (stdlib-only, offline, Class 0).

Usage: scaffold.py --template canvas|three --out <dir> --name <slug> [--force]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = TOOL_DIR / "templates"
TEMPLATES = ("canvas", "three")
SLUG_RE = re.compile(r"[a-z][a-z0-9-]{0,63}")

# Exact pins. Bump them together, then rerun evals/test_web_proto.py online.
DEV_DEPENDENCIES = {
    "@playwright/test": "1.65.2",
    "typescript": "7.0.2",
    "vite": "8.4.2",
    "vitest": "5.1.2",
}
THREE_VERSION = "0.187.0"


def package_json(template: str, name: str) -> str:
    dev = dict(DEV_DEPENDENCIES)
    data: dict[str, object] = {
        "name": name,
        "version": "0.0.0",
        "private": True,
        "type": "module",
        "engines": {"node": "^22.12.0 || ^24.0.0 || >=26.0.0"},
        "scripts": {
            "dev": "vite --host 127.0.0.1",
            "typecheck": "tsc --noEmit",
            "test": "vitest run",
            "build": "vite build",
            "verify": "vite build && node verify.mjs",
            "check": "npm run typecheck && npm test && npm run verify",
        },
    }
    if template == "three":
        data["dependencies"] = {"three": THREE_VERSION}
        dev["@types/three"] = THREE_VERSION
    data["devDependencies"] = dict(sorted(dev.items()))
    return json.dumps(data, indent=2) + "\n"


def collect(template: str, name: str) -> dict[str, bytes]:
    """Return every scaffold file as {relative path: content}."""
    files: dict[str, bytes] = {}
    for root in (TEMPLATES_DIR / "common", TEMPLATES_DIR / template):
        for src in sorted(p for p in root.rglob("*") if p.is_file()):
            files[src.relative_to(root).as_posix()] = src.read_bytes()
    # Stored undotted so the template does not act on this repository.
    files[".gitignore"] = files.pop("gitignore")
    files["godot-handoff.md"] = (TEMPLATES_DIR / "godot-handoff.md").read_bytes()
    for module in ("verify_browser.mjs", "verdict.mjs"):
        files[f"scripts/{module}"] = (TOOL_DIR / module).read_bytes()
    files = {rel: data.replace(b"__NAME__", name.encode()) for rel, data in files.items()}
    files["package.json"] = package_json(template, name).encode()
    return files


def scaffold(template: str, out: Path, name: str, force: bool) -> list[str]:
    if not SLUG_RE.fullmatch(name):
        raise ValueError(f"invalid --name {name!r} (use lowercase letters, digits and hyphens)")
    if out.exists() and not out.is_dir():
        raise ValueError(f"--out is not a directory: {out}")
    if out.is_dir() and any(out.iterdir()) and not force:
        raise ValueError(f"--out is not empty: {out} (use --force to overwrite scaffold files)")
    files = collect(template, name)
    for rel, data in files.items():
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return sorted(files)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scaffold", description="Create a quick web prototype project.")
    parser.add_argument("--template", required=True, choices=TEMPLATES)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--name", required=True, help="lowercase slug, used as the package name")
    parser.add_argument(
        "--force", action="store_true", help="overwrite scaffold files in a non-empty directory; other files stay"
    )
    args = parser.parse_args(argv)
    try:
        files = scaffold(args.template, args.out, args.name, args.force)
    except (OSError, ValueError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2
    print(f"Created {args.template} prototype {args.name!r} in {args.out} ({len(files)} files)")
    print("Next: npm install && npx playwright install chromium --only-shell && npm run check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
