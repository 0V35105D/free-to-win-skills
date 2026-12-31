"""QA checks and the one way results reach disk: staged, atomic, all or nothing."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .io import InputError, child_path, json_text, read_json, sha256_bytes

MANIFEST = "art2d-manifest.json"
MANIFEST_SCHEMA = "art2d.manifest.v1"
EXIT_PASS, EXIT_ERROR, EXIT_QA_FAIL = 0, 1, 4


@dataclass
class Result:
    """What a command made: files by relative path (bytes or text), its checks and a short summary."""
    files: dict[str, bytes | str]
    checks: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)


def check(ident: str, ok: bool, value: Any, threshold: Any) -> dict[str, Any]:
    return {"id": ident, "status": "pass" if ok else "fail", "value": value, "threshold": threshold}


def status_of(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(item["status"] == "fail" for item in checks) else "pass"


def _owned_files(target: Path) -> set[str]:
    """The files a former publish wrote; refuses a folder this package did not make."""
    manifest = target / MANIFEST
    if target.is_symlink() or not target.is_dir() or not manifest.is_file():
        raise InputError(f"{target} was not published by art2d; --force will not replace it")
    doc = read_json(manifest)
    if doc.get("schema") != MANIFEST_SCHEMA or not isinstance(doc.get("files"), dict):
        raise InputError(f"{manifest} is not an art2d manifest; --force will not replace the folder")
    return {MANIFEST, *doc["files"]}


def publish(result: Result, out: str | Path, command: str, force: bool = False) -> int:
    """Write ``result`` to the folder ``out`` in one rename and print one JSON line.

    A failed check publishes nothing and returns 4; the destination stays as it was. ``force``
    replaces only a folder art2d published, and keeps the files others added to it (for example
    Godot's .import sidecars).
    """
    target = Path(out)
    status = status_of(result.checks)
    line = {"command": command, "status": status, **result.summary}
    if status == "fail":
        line["failed"] = [item for item in result.checks if item["status"] == "fail"]
        print(json.dumps(line, allow_nan=False))
        return EXIT_QA_FAIL
    replacing = os.path.lexists(target)
    owned: set[str] = set()
    if replacing:
        if not force:
            raise InputError(f"{target} exists; choose a new --out or pass --force")
        owned = _owned_files(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{target.name}.stage-", dir=target.parent))
    try:
        stage.chmod(0o755)
        digests = {}
        for name, content in result.files.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            path = child_path(stage, name, "output")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            digests[name] = sha256_bytes(data)
        manifest = {"schema": MANIFEST_SCHEMA, "command": command, "checks": result.checks, "files": digests}
        (stage / MANIFEST).write_text(json_text(manifest), encoding="utf-8")
        if replacing:
            for path in target.rglob("*"):
                name = path.relative_to(target).as_posix()
                if path.is_file() and name not in owned and not (stage / name).exists():
                    (stage / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, stage / name)
            backup = Path(tempfile.mkdtemp(prefix=f".{target.name}.old-", dir=target.parent)) / "old"
            os.rename(target, backup)
            try:
                os.rename(stage, target)
            except OSError:
                os.rename(backup, target)
                backup.parent.rmdir()
                raise
            shutil.rmtree(backup.parent)
        else:
            os.rename(stage, target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    line["out"] = str(target)
    line["files"] = sorted(digests)
    print(json.dumps(line, allow_nan=False))
    return EXIT_PASS
