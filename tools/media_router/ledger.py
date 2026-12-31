"""Hash-chained, append-only spend ledger and the disclosure table generated from it."""

from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterator

from media_router import Refused, canonical, sha256_hex
from media_router.prices import show

LEDGER_NAME = "media_ledger.jsonl"
DISCLOSURE_REL = "docs/ai-assets.md"
ZERO_HASH = "0" * 64
UNITS = ("usd_micros", "calls")
EVENTS = ("genesis", "reserve", "task", "output", "reconcile")
KEY_COLUMN = "Quote ID"
GENERATED_COLUMNS = (KEY_COLUMN, "Date", "Provider", "Model", "Operation", "Prompt SHA-256", "Cost", "Status", "Files")
HAND_COLUMNS = ("Used in", "Human edits")


def _is_amount(value: Any) -> bool:
    return type(value) is int and value >= 0


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]


def parse(raw: bytes) -> list[dict[str, Any]]:
    """Return every entry, or refuse if any byte, link, or event is not what append() would have written."""

    def corrupt(line_no: int, why: str) -> Refused:
        return Refused(f"ledger is corrupt at line {line_no}: {why}; restore {LEDGER_NAME} from git")

    if not raw:
        raise corrupt(1, "file is empty")
    if not raw.endswith(b"\n"):
        raise corrupt(raw.count(b"\n") + 1, "last line is incomplete")
    entries: list[dict[str, Any]] = []
    reserved: dict[str, dict[str, Any]] = {}
    closed: set[str] = set()
    prev = ZERO_HASH
    for idx, line in enumerate(raw[:-1].split(b"\n")):
        no = idx + 1
        try:
            entry = json.loads(line.decode("utf-8"))
            if not isinstance(entry, dict) or canonical(entry).encode() != line:
                raise ValueError("not a canonical JSON object")
        except ValueError as exc:
            raise corrupt(no, str(exc)) from exc
        body = {k: v for k, v in entry.items() if k != "hash"}
        if entry.get("hash") != sha256_hex(canonical(body)):
            raise corrupt(no, "hash mismatch")
        if entry.get("prev") != prev or type(entry.get("seq")) is not int or entry["seq"] != idx:
            raise corrupt(no, "broken chain")
        event = entry.get("event")
        if event not in EVENTS or (event == "genesis") != (idx == 0):
            raise corrupt(no, f"unexpected event {event!r}")
        qid = entry.get("quote_id")
        if event == "reserve":
            if not isinstance(qid, str) or qid in reserved:
                raise corrupt(no, "quote reserved twice")
            if entry.get("unit") not in UNITS or not _is_amount(entry.get("amount")):
                raise corrupt(no, "bad reservation amount")
            reserved[qid] = entry
        elif event != "genesis":
            if qid not in reserved or qid in closed:
                raise corrupt(no, f"{event} without an open reservation")
            if event == "reconcile":
                if not _is_amount(entry.get("charged")):
                    raise corrupt(no, "bad reconciled amount")
                closed.add(qid)
        prev = entry["hash"]
        entries.append(entry)
    return entries


class Session:
    """The verified ledger while its lock is held."""

    def __init__(self, fh: BinaryIO, now: Callable[[], datetime]) -> None:
        self._fh = fh
        self._now = now
        fh.seek(0)
        raw = fh.read()
        self._size = len(raw)
        self.entries = parse(raw)

    @property
    def ledger_id(self) -> str:
        return self.entries[0]["hash"]

    def reserved(self, quote_id: str) -> bool:
        return any(e["event"] == "reserve" and e["quote_id"] == quote_id for e in self.entries)

    def committed(self, unit: str) -> int:
        """Reconciled charges plus the full amount of every reservation still open."""
        amounts: dict[str, int] = {}
        for e in self.entries:
            if e["event"] == "reserve" and e["unit"] == unit:
                amounts[e["quote_id"]] = e["amount"]
            elif e["event"] == "reconcile" and e["quote_id"] in amounts:
                amounts[e["quote_id"]] = e["charged"]
        return sum(amounts.values())

    def finished_mesh(self, ref: str) -> dict[str, Any] | None:
        """Find a finished Meshy mesh by its task ID or by the SHA-256 of its downloaded file."""
        meshes = {
            e["quote_id"]
            for e in self.entries
            if e["event"] == "reserve" and e["provider"] == "meshy" and e["operation"] in ("text-to-3d", "image-to-3d")
        }
        for e in self.entries:
            if e["event"] == "output" and e["quote_id"] in meshes and ref and ref in (e["task_id"], e["sha256"]):
                return e
        return None

    def append(self, event: str, **fields: Any) -> dict[str, Any]:
        entry = {
            "seq": len(self.entries),
            "ts": self._now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "event": event,
            "prev": self.entries[-1]["hash"],
            **fields,
        }
        entry["hash"] = sha256_hex(canonical(entry))
        fd = self._fh.fileno()
        data = (canonical(entry) + "\n").encode()
        os.lseek(fd, self._size, os.SEEK_SET)
        try:
            _write_all(fd, data)
            os.fsync(fd)
        except OSError:
            os.ftruncate(fd, self._size)
            raise
        self._size += len(data)
        self.entries.append(entry)
        return entry


class Ledger:
    def __init__(self, root: Path, now: Callable[[], datetime]) -> None:
        self.path = root / LEDGER_NAME
        self._now = now

    @contextmanager
    def locked(self) -> Iterator[Session]:
        try:
            fh = open(self.path, "r+b", buffering=0)
        except OSError as exc:
            raise Refused(f"ledger {LEDGER_NAME} is missing or unreadable ({exc.strerror})") from exc
        with fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                same = os.path.samestat(os.fstat(fh.fileno()), os.stat(self.path))
            except FileNotFoundError:
                same = False
            if not same:
                raise Refused("ledger was replaced while waiting for its lock; try again")
            yield Session(fh, self._now)

    def ensure(self, *, quotes_exist: Callable[[], bool]) -> None:
        """Create the genesis entry for a new project; never silently restart a lost ledger."""
        if self.path.exists():
            return
        if quotes_exist() and not self.path.exists():
            raise Refused(f"quotes exist but {LEDGER_NAME} is missing; restore it from git")
        entry = {
            "seq": 0,
            "ts": self._now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "event": "genesis",
            "prev": ZERO_HASH,
            "nonce": os.urandom(16).hex(),
        }
        entry["hash"] = sha256_hex(canonical(entry))
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".media_ledger-")
        try:
            with os.fdopen(fd, "wb") as fh:
                os.fchmod(fd, 0o644)
                fh.write((canonical(entry) + "\n").encode())
                fh.flush()
                os.fsync(fd)
            try:
                os.link(tmp, self.path)  # atomic, and fails if another process got there first
            except FileExistsError:
                pass
        finally:
            os.unlink(tmp)
        dir_fd = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


def _cells(line: str) -> list[str]:
    body = line.strip().removeprefix("|")
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", body)]


def _row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _generated_rows(entries: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    units: dict[str, str] = {}
    files: dict[str, list[str]] = {}
    for e in entries:
        qid = e.get("quote_id", "")
        if e["event"] == "reserve":
            units[qid] = e["unit"]
            files[qid] = []
            rows[qid] = {
                KEY_COLUMN: qid,
                "Date": e["ts"][:10],
                "Provider": e["provider"],
                "Model": e["model"],
                "Operation": e["operation"],
                "Prompt SHA-256": e["prompt_sha256"][:12],
                "Cost": f"{show(e['unit'], e['amount'])} (reserved)",
                "Status": "reserved",
                "Files": "",
            }
        elif e["event"] == "output" and e["path"]:
            files[qid].append(e["path"])
            rows[qid]["Files"] = ", ".join(files[qid])
        elif e["event"] == "reconcile":
            rows[qid]["Cost"] = show(units[qid], e["charged"])
            rows[qid]["Status"] = e["status"]
    return {q: {k: v.replace("|", "\\|") for k, v in r.items()} for q, r in rows.items()}


def merge_disclosure(text: str, entries: list[dict[str, Any]]) -> str:
    """Update generated cells by column name; leave every other cell, row, and line as it was."""
    rows = _generated_rows(entries)
    lines = text.split("\n")
    head = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("|") and KEY_COLUMN in _cells(ln)), None)
    if head is None:
        table = [_row([*GENERATED_COLUMNS, *HAND_COLUMNS]), _row(["---"] * (len(GENERATED_COLUMNS) + len(HAND_COLUMNS)))]
        prefix = text.rstrip("\n") + "\n\n" if text.strip() else "# AI-generated assets\n\n"
        lines = (prefix + "\n".join(table) + "\n").split("\n")
        head = len(lines) - 3
    eol = "\r" if lines[head].endswith("\r") else ""
    columns = _cells(lines[head])
    missing = [c for c in GENERATED_COLUMNS if columns.count(c) != 1]
    if missing:
        raise Refused(f"{DISCLOSURE_REL}: table must have exactly one of each column: {', '.join(missing)}")
    end = head + 1
    while end < len(lines) and lines[end].lstrip().startswith("|"):
        end += 1
    if end == head + 1 or not all(re.fullmatch(r":?-+:?", c) for c in _cells(lines[head + 1])):
        raise Refused(f"{DISCLOSURE_REL}: the table header has no separator row")
    key_at = columns.index(KEY_COLUMN)
    seen: set[str] = set()
    for i in range(head + 2, end):
        cells = _cells(lines[i])
        qid = cells[key_at] if key_at < len(cells) else ""
        if qid not in rows:
            continue
        if len(cells) > len(columns):
            raise Refused(f"{DISCLOSURE_REL} line {i + 1}: more cells than columns; escape '|' as '\\|'")
        seen.add(qid)
        merged = cells + [""] * (len(columns) - len(cells))
        for at, name in enumerate(columns):
            if name in rows[qid]:
                merged[at] = rows[qid][name]
        if merged != cells:
            lines[i] = _row(merged) + eol
    new = [_row([r.get(c, "") for c in columns]) + eol for q, r in rows.items() if q not in seen]
    lines[end:end] = new
    return "\n".join(lines)


def sync_disclosure(root: Path, session: Session) -> bool:
    """Rewrite docs/ai-assets.md from the ledger. The caller holds the ledger lock."""
    path = root / DISCLOSURE_REL
    old = path.read_bytes().decode("utf-8") if path.exists() else None
    new = merge_disclosure(old or "", session.entries)
    if new == old:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".ai-assets-")
    try:
        with os.fdopen(fd, "wb") as fh:
            os.fchmod(fd, path.stat().st_mode & 0o777 if path.exists() else 0o644)
            fh.write(new.encode("utf-8"))
            fh.flush()
            os.fsync(fd)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise
    return True
