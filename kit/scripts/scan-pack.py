#!/usr/bin/env python3
"""Fails when a release still holds the debug driver.

usage: scan-pack.py <exported .pck, .zip, binary with an embedded pack, or folder>...

Exit codes: 0 clean, 1 debug files or references found, or the pack could not be read,
2 not verified (compressed scripts could not be read without Python 3.14 zstd).
"""

from __future__ import annotations

import re
import struct
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

try:
    from compression import zstd  # Python 3.14+
except ImportError:
    zstd = None

DRIVER = re.compile(rb"(?<![A-Za-z0-9_])(?:boot|agent_bridge)\.gdc?(?![A-Za-z0-9_])")
MAGIC = b"GDPC"
ENCRYPTED = 1
unread: list[str] = []  # Compressed scripts this Python cannot open.


def pack_start(data: bytes) -> int | None:
    """Offset of the Godot pack in a .pck, or in a binary that ends with an embedded one."""
    if data.startswith(MAGIC):
        return 0
    if len(data) > 12 and data.endswith(MAGIC):
        return len(data) - 12 - struct.unpack_from("<Q", data, len(data) - 12)[0]
    return None


def read_pack(data: bytes, start: int) -> Iterator[tuple[str, bytes]]:
    """Yields each file of a pack in format 3 or 4 (Godot 4.5 and later)."""
    if start < 0 or data[start : start + 4] != MAGIC:
        raise ValueError("no pack header")
    version, _major, _minor, _patch, flags, base, directory = struct.unpack_from("<5I2Q", data, start + 4)
    if version not in (3, 4):
        raise ValueError(f"pack format {version} is not supported")
    if flags & ENCRYPTED:
        raise ValueError("the file list is encrypted")
    at = start + directory
    (count,) = struct.unpack_from("<I", data, at)
    if count == 0:
        raise ValueError("the pack is empty")
    at += 4
    for _ in range(count):
        (length,) = struct.unpack_from("<I", data, at)
        name = data[at + 4 : at + 4 + length].rstrip(b"\0").decode("utf-8")
        at += 4 + length
        offset, size = struct.unpack_from("<2Q", data, at)
        at += 36  # offset, size, MD5, flags
        body = data[start + base + offset : start + base + offset + size]
        if not name or len(body) != size:
            raise ValueError("the pack is cut short")
        yield name, body


def problems(name: str, data: bytes) -> list[str]:
    """What is wrong with one file, looking inside packs and archives."""
    path = name.removeprefix("res://")
    found = []
    if "debug" in path.split("/")[:-1]:
        found.append(f"{name}: is in a debug/ folder")
    elif DRIVER.search(path.encode()):
        found.append(f"{name}: is the debug driver")

    start = pack_start(data)
    if start is not None:
        for inner, body in read_pack(data, start):
            found += [f"{name} > {line}" for line in problems(inner, body)]
        return found

    if data.startswith(b"GDSC") and struct.unpack_from("<I", data, 8)[0]:  # Compressed script tokens.
        if zstd is None:
            unread.append(name)
            return found
        data = zstd.decompress(data[12:])
    match = DRIVER.search(data)
    if match and not found:
        found.append(f"{name}: refers to {match.group().decode()}")
    return found


def scan(target: Path) -> list[str]:
    if target.is_dir():
        files = [p for p in sorted(target.rglob("*")) if p.is_file()]
        if not files:
            raise ValueError("the folder is empty")
        return [line for p in files for line in scan_file(p, p.relative_to(target).as_posix())]
    return scan_file(target, target.name)


def scan_file(path: Path, name: str) -> list[str]:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            members = [m for m in archive.namelist() if not m.endswith("/")]
            return [f"{name} > {line}" for m in members for line in problems(m, archive.read(m))]
    data = path.read_bytes()
    if path.suffix == ".pck" and pack_start(data) is None:
        raise ValueError(f"{name} is not a Godot pack")
    return problems(name, data)


def main(targets: list[str]) -> int:
    unread.clear()
    if not targets or targets[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if targets else 1
    failed = False
    for target in targets:
        try:
            lines = scan(Path(target))
        except Exception as error:  # Whatever stops the scan, an unread pack is never a clean one.
            lines = [f"could not be read: {error}"]
        for line in lines:
            print(f"FAIL {target}: {line}")
        failed = failed or bool(lines)
    if unread:
        print(f"NOT VERIFIED: references inside {len(unread)} compressed script(s), which needs Python 3.14")
    if failed:
        return 1
    if unread:
        return 2
    print("OK: no debug driver in the pack")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
