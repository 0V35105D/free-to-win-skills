"""Two-layer procedural material recipe & tips pool (Suite Pool + Project Pool) (stdlib-only, Class 0)."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

from .catalog import Catalog, parse_lenient_json
from .graph import apply_overrides, save_ptex
from .ingest import scan_metadata_privacy
from .validator import validate_ptex

HERE = Path(__file__).resolve().parent
SUITE_POOL_DIR = HERE / "recipe_pool"
DEFAULT_PROJECT_POOL_REL = Path("art") / "materials" / "pool"
LOCK_NAME = ".pool.lock"
SLUG_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
SHA256_RE = re.compile(r"[0-9a-fA-F]{64}")
PROVENANCES = ("real_run", "validated_only")


class PoolError(RuntimeError):
    """Raised on invalid pool entries, privacy violations, or failed validation."""


def _require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PoolError(f"{field!r} must be a non-empty string")
    return value.strip()


def _raise_privacy(issues: list[str]) -> None:
    if issues:
        raise PoolError("Privacy check failed:\n" + "\n".join(issues))


def _check_sha256(recipe_id: str, stored: Any, raw: bytes) -> None:
    if not isinstance(stored, str) or not stored:
        raise PoolError(f"Recipe {recipe_id!r} has no recorded sha256; re-add it to the pool")
    actual = hashlib.sha256(raw).hexdigest()
    if stored != actual:
        raise PoolError(f"Recipe {recipe_id!r} sha256 mismatch: recorded {stored}, file is {actual}")


def _parse_ptex(raw: bytes, path: Path) -> dict[str, Any]:
    try:
        doc = parse_lenient_json(raw.decode("utf-8"))
    except ValueError as exc:
        raise PoolError(f"{path}: invalid .ptex JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise PoolError(f"{path}: .ptex root must be a JSON object")
    return doc


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        tmp.unlink(missing_ok=True)
        with tmp.open("xb") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    _atomic_write_bytes(path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))


@contextmanager
def _pool_lock(pool_dir: Path) -> Iterator[None]:
    """Serialize read-modify-write updates of one pool.

    The lock file is removed on release so the installer never copies it into game repos;
    waiters therefore re-check that the file they locked is still the one on disk.
    """
    pool_dir.mkdir(parents=True, exist_ok=True)
    lock_path = pool_dir / LOCK_NAME
    while True:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                current = os.path.samestat(os.fstat(fd), os.lstat(lock_path))
            except FileNotFoundError:
                current = False
            if not current:
                continue
            try:
                yield
            finally:
                lock_path.unlink(missing_ok=True)
            return
        finally:
            os.close(fd)


def _load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.is_file():
        return dict(default)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise PoolError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PoolError(f"{path}: expected JSON object")
    return data


def _safe_pool_file(pool_dir: Path, rel: Any) -> Path:
    """Resolve a pool-relative file strictly inside pool_dir, refusing traversal and symlinks."""
    if not isinstance(rel, str) or not rel.strip() or "\0" in rel or "\\" in rel:
        raise PoolError(f"Invalid pool file path {rel!r}; expected a non-empty relative path")
    parts = PurePosixPath(rel).parts
    if not parts or rel.startswith("/") or ".." in parts:
        raise PoolError(f"Unsafe pool file path {rel!r}; must stay inside the pool")
    base = pool_dir.resolve()
    cur = base
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            raise PoolError(f"Unsafe pool file path {rel!r}; symlinks are not allowed")
    if not cur.resolve().is_relative_to(base):
        raise PoolError(f"Unsafe pool file path {rel!r}; must stay inside the pool")
    return cur


def _load_index(pool_dir: Path, key: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load and strictly validate pool.json (key 'recipes') or tips.json (key 'tips')."""
    path = pool_dir / ("pool.json" if key == "recipes" else "tips.json")
    data = _load_json(path, {"schema_version": 1, key: []})
    version = data.get("schema_version")
    if type(version) is not int or version != 1:
        raise PoolError(f"{path}: unsupported schema_version {version!r}; expected 1")
    entries = data.get(key)
    if not isinstance(entries, list):
        raise PoolError(f"{path}: {key!r} must be a list")
    seen_ids: set[str] = set()
    for idx, entry in enumerate(entries):
        where = f"{path}: {key}[{idx}]"
        if not isinstance(entry, dict):
            raise PoolError(f"{where} must be an object")
        try:
            entry_id = _check_slug(entry.get("id"))
            if key == "recipes":
                _safe_pool_file(pool_dir, entry.get("file"))
            for field in ("title",) if key == "recipes" else ("tip", "category"):
                _require_text(entry.get(field), field)
        except PoolError as exc:
            raise PoolError(f"{where}: {exc}") from exc
        if entry_id in seen_ids:
            raise PoolError(f"{where}: duplicate id {entry_id!r}")
        seen_ids.add(entry_id)
        if key == "recipes":
            if entry.get("provenance") not in PROVENANCES:
                raise PoolError(f"{where}: 'provenance' must be real_run or validated_only")
            sha = entry.get("sha256")
            if sha is None or sha == "":
                raise PoolError(f"{where}: recipe {entry_id!r} has no recorded sha256")
            if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha):
                raise PoolError(f"{where}: recipe {entry_id!r} sha256 must be 64 hex characters")
        for field in ("title", "category", "description"):
            if not isinstance(entry.get(field, ""), str):
                raise PoolError(f"{where}: {field!r} must be a string")
        for field in ("tags", "tweakable_params"):
            val = entry.get(field, [])
            if not isinstance(val, list) or not all(isinstance(item, str) for item in val):
                raise PoolError(f"{where}: {field!r} must be a list of strings")
        if not isinstance(entry.get("source", {}), dict):
            raise PoolError(f"{where}: 'source' must be an object")
    return data, entries


def _require_suite_repo(suite_pool: Path) -> None:
    repo_root = suite_pool.resolve().parent.parent.parent
    if not (repo_root / "packs" / "profiles.json").is_file() or (repo_root / ".ftw-lock.json").exists():
        raise PoolError(
            f"Refusing Suite Pool write: {repo_root} is not the free-to-win-skills source repo; "
            "use a Project Pool instead"
        )


def _guard_suite_write(pool_dir: Path) -> None:
    if pool_dir.resolve() == SUITE_POOL_DIR.resolve():
        _require_suite_repo(pool_dir)


def _resolve_project_pool(project_pool: str | Path | None) -> Path | None:
    if project_pool is not None:
        return Path(project_pool).resolve()
    cand = Path.cwd() / DEFAULT_PROJECT_POOL_REL
    return cand.resolve() if cand.is_dir() else None


def _check_slug(item_id: Any) -> str:
    if not isinstance(item_id, str) or not SLUG_RE.fullmatch(item_id):
        raise PoolError(f"Invalid id {item_id!r}; use lowercase letters, digits, '-' or '_'")
    return item_id


def _load_pool_recipes(pool_dir: Path, layer: str) -> list[dict[str, Any]]:
    return [
        {
            **entry,
            "layer": layer,
            "pool_dir": str(pool_dir),
            "ptex_path": str(_safe_pool_file(pool_dir, entry["file"])),
        }
        for entry in _load_index(pool_dir, "recipes")[1]
    ]


def _load_pool_tips(pool_dir: Path, layer: str) -> list[dict[str, Any]]:
    return [{**entry, "layer": layer} for entry in _load_index(pool_dir, "tips")[1]]


def list_recipes(
    *,
    query: str = "",
    category: str | None = None,
    suite_pool: Path = SUITE_POOL_DIR,
    project_pool: str | Path | None = None,
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for rec in _load_pool_recipes(suite_pool, "suite"):
        merged[rec["id"]] = rec
    ppool = _resolve_project_pool(project_pool)
    if ppool is not None and ppool != suite_pool.resolve():
        for rec in _load_pool_recipes(ppool, "project"):
            merged[rec["id"]] = rec

    q = query.strip().lower()
    cat_f = category.strip().lower() if category else ""
    out: list[dict[str, Any]] = []
    for rec in sorted(merged.values(), key=lambda r: r["id"]):
        if cat_f and cat_f not in str(rec.get("category", "")).lower():
            continue
        if q:
            hay = " ".join(
                [
                    str(rec.get("id", "")),
                    str(rec.get("title", "")),
                    str(rec.get("category", "")),
                    str(rec.get("description", "")),
                    " ".join(str(t) for t in rec.get("tags", [])),
                ]
            ).lower()
            if q not in hay:
                continue
        out.append(rec)
    return out


def get_recipe(
    recipe_id: str,
    *,
    suite_pool: Path = SUITE_POOL_DIR,
    project_pool: str | Path | None = None,
) -> dict[str, Any]:
    for rec in list_recipes(suite_pool=suite_pool, project_pool=project_pool):
        if rec["id"] == recipe_id:
            return rec
    raise PoolError(f"Recipe not found: {recipe_id!r}")


def instantiate_recipe(
    recipe_id: str,
    out_ptex: str | Path,
    *,
    overrides: list[str] | None = None,
    suite_pool: Path = SUITE_POOL_DIR,
    project_pool: str | Path | None = None,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    rec = get_recipe(recipe_id, suite_pool=suite_pool, project_pool=project_pool)
    src = Path(rec["ptex_path"])
    if not src.is_file():
        raise PoolError(f"Recipe graph missing: {src}")
    raw = src.read_bytes()
    _check_sha256(recipe_id, rec.get("sha256"), raw)
    cat = catalog or Catalog()
    doc = _parse_ptex(raw, src)
    applied = apply_overrides(doc, overrides or [], catalog=cat)
    val = validate_ptex(doc, cat)
    if val["verdict"] == "NO_SHIP":
        raise PoolError(f"Instantiated recipe {recipe_id!r} failed validation: {'; '.join(val['errors'])}")
    dest = save_ptex(doc, out_ptex)
    return {
        "recipe_id": recipe_id,
        "output": str(dest),
        "applied_overrides": applied,
        "validation": val,
    }


def add_recipe(
    recipe_id: str,
    ptex_path: str | Path,
    *,
    pool_dir: str | Path,
    title: str,
    category: str,
    description: str,
    tags: list[str] | None = None,
    tweakable_params: list[str] | None = None,
    provenance: str = "validated_only",
    source: dict[str, Any] | None = None,
    catalog: Catalog | None = None,
    overwrite: bool = False,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    rid = _check_slug(recipe_id)
    target_pool = Path(pool_dir).resolve()
    _guard_suite_write(target_pool)
    clean_title = _require_text(title, "title")
    clean_category = _require_text(category, "category")
    if provenance not in PROVENANCES:
        raise PoolError(f"Invalid provenance {provenance!r}; expected real_run or validated_only")
    src = Path(ptex_path).resolve()
    if not src.is_file():
        raise PoolError(f".ptex file not found: {src}")

    # Hash, validate, scan, and store the same bytes so a concurrent edit cannot slip through.
    raw = src.read_bytes()
    if expected_sha256 is not None:
        _check_sha256(rid, expected_sha256, raw)

    entry: dict[str, Any] = {
        "id": rid,
        "title": clean_title,
        "category": clean_category,
        "description": description.strip(),
        "file": f"recipes/{rid}.ptex",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "provenance": provenance,
        "tags": sorted({t.strip().lower() for t in (tags or []) if t.strip()}),
        "tweakable_params": list(tweakable_params or []),
        "source": source or {"kind": "authored", "title": clean_title},
    }
    # Scan before parsing and validation, whose diagnostics quote node names and parameters.
    # Tags are scanned as given because lowercasing them can hide a match. The raw text also
    # covers duplicate members that parsing drops; the parsed graph covers JSON-escaped text.
    ptex_label = f"recipe.{rid}.ptex"
    _raise_privacy(
        scan_metadata_privacy({**entry, "tags": list(tags or [])}, label=f"recipe.{rid}")
        + scan_metadata_privacy(raw.decode("utf-8", errors="replace"), label=ptex_label)
    )
    doc = _parse_ptex(raw, src)
    _raise_privacy(scan_metadata_privacy(doc, label=ptex_label))
    val = validate_ptex(doc, catalog or Catalog())
    if val["verdict"] == "NO_SHIP":
        raise PoolError(f"Refusing invalid .ptex for recipe {rid!r}: {'; '.join(val['errors'])}")

    with _pool_lock(target_pool):
        data, recipes = _load_index(target_pool, "recipes")
        existing_idx = next((i for i, r in enumerate(recipes) if r["id"] == rid), None)
        if existing_idx is not None and not overwrite:
            raise PoolError(f"Recipe {rid!r} already exists in {target_pool} (use --overwrite)")
        dest = _safe_pool_file(target_pool, entry["file"])
        had_dest = dest.exists()
        if had_dest and not dest.is_file():
            raise PoolError(f"Recipe destination is not a regular file: {dest}")
        if had_dest and existing_idx is None and not overwrite:
            raise PoolError(f"Unregistered file already exists: {dest} (use --overwrite)")

        if existing_idx is not None:
            recipes[existing_idx] = entry
        else:
            recipes.append(entry)
        recipes.sort(key=lambda r: r["id"])
        data["schema_version"] = 1

        backup = dest.with_name(f".{dest.name}.bak.{os.getpid()}")
        try:
            if had_dest:
                backup.unlink(missing_ok=True)
                shutil.copy2(dest, backup)
            try:
                _atomic_write_bytes(dest, raw)
                _atomic_write_json(target_pool / "pool.json", data)
            except BaseException:
                # Keep graph and index consistent when either write fails.
                if had_dest:
                    os.replace(backup, dest)
                else:
                    dest.unlink(missing_ok=True)
                raise
        finally:
            backup.unlink(missing_ok=True)
    return entry


def list_tips(
    *,
    query: str = "",
    category: str | None = None,
    suite_pool: Path = SUITE_POOL_DIR,
    project_pool: str | Path | None = None,
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for tip in _load_pool_tips(suite_pool, "suite"):
        merged[tip["id"]] = tip
    ppool = _resolve_project_pool(project_pool)
    if ppool is not None and ppool != suite_pool.resolve():
        for tip in _load_pool_tips(ppool, "project"):
            merged[tip["id"]] = tip

    q = query.strip().lower()
    cat_f = category.strip().lower() if category else ""
    out: list[dict[str, Any]] = []
    for tip in sorted(merged.values(), key=lambda t: (str(t.get("category", "")), t["id"])):
        if cat_f and cat_f not in str(tip.get("category", "")).lower():
            continue
        if q:
            hay = " ".join(
                [
                    str(tip.get("id", "")),
                    str(tip.get("category", "")),
                    str(tip.get("tip", "")),
                    " ".join(str(x) for x in tip.get("tags", [])),
                ]
            ).lower()
            if q not in hay:
                continue
        out.append(tip)
    return out


def add_tip(
    tip_id: str,
    *,
    pool_dir: str | Path,
    category: str,
    tip_text: str,
    tags: list[str] | None = None,
    source: dict[str, Any] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    tid = _check_slug(tip_id)
    target_pool = Path(pool_dir).resolve()
    _guard_suite_write(target_pool)
    raw_tags = list(tags or [])
    tip_source = source or {"kind": "field_note"}
    _raise_privacy(
        scan_metadata_privacy(
            {"id": tid, "category": category, "tip": tip_text, "tags": raw_tags, "source": tip_source},
            label=f"tip.{tid}",
        )
    )
    entry: dict[str, Any] = {
        "id": tid,
        "category": _require_text(category, "category"),
        "tip": _require_text(tip_text, "tip"),
        "tags": sorted({t.strip().lower() for t in raw_tags if t.strip()}),
        "source": tip_source,
    }

    with _pool_lock(target_pool):
        data, tips = _load_index(target_pool, "tips")
        existing_idx = next((i for i, t in enumerate(tips) if t["id"] == tid), None)
        if existing_idx is not None and not overwrite:
            raise PoolError(f"Tip {tid!r} already exists in {target_pool} (use --overwrite)")
        if existing_idx is not None:
            tips[existing_idx] = entry
        else:
            tips.append(entry)
        tips.sort(key=lambda t: (t.get("category", ""), t["id"]))
        data["schema_version"] = 1
        _atomic_write_json(target_pool / "tips.json", data)
    return entry


def render_tips_markdown(suite_pool: Path = SUITE_POOL_DIR) -> str:
    _, tips = _load_index(suite_pool, "tips")
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for tip in tips:
        cat = str(tip.get("category", "General")).strip() or "General"
        by_cat.setdefault(cat, []).append(tip)

    lines = [
        "# Material Maker Tips Pool",
        "",
        "Generated from `tools/materials/recipe_pool/tips.json` by `materials.py ingest sync-docs`.",
        "Do not edit manually; add tips to a Project Pool or Suite Pool and re-sync.",
        "",
    ]
    for cat in sorted(by_cat):
        lines.append(f"## {cat}")
        lines.append("")
        for tip in sorted(by_cat[cat], key=lambda t: str(t.get("id", ""))):
            src = tip.get("source", {})
            src_parts = [
                f"{prefix}{src[key]}"
                for key, prefix in (("title", ""), ("creator", "by "), ("timestamp", "@ "))
                if src.get(key)
            ]
            src_note = f" *(source: {' '.join(src_parts)})*" if src_parts else ""
            lines.append(f"- **`{tip['id']}`:** {tip['tip']}{src_note}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def sync_tips_md(
    suite_pool: Path = SUITE_POOL_DIR,
    tips_md_path: Path | None = None,
) -> Path:
    # Without an explicit destination this writes into the suite's packs/ tree.
    _guard_suite_write(SUITE_POOL_DIR if tips_md_path is None else suite_pool)
    dest = tips_md_path or (
        HERE.parent.parent / "packs" / "art-materials" / "skills" / "game-materials" / "references" / "tips.md"
    )
    content = render_tips_markdown(suite_pool)
    privacy_issues = scan_metadata_privacy(content, label="tips.md")
    if privacy_issues:
        raise PoolError("Privacy check failed on generated tips.md:\n" + "\n".join(privacy_issues))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return dest


def promote(
    kind: str,
    item_id: str,
    *,
    from_pool: str | Path,
    suite_pool: Path = SUITE_POOL_DIR,
    tips_md_path: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    _guard_suite_write(suite_pool)
    src_pool = Path(from_pool).resolve()
    if kind == "recipe":
        rec = next((r for r in _load_index(src_pool, "recipes")[1] if r["id"] == item_id), None)
        if not rec:
            raise PoolError(f"Recipe {item_id!r} not found in {src_pool}")
        # add_recipe re-validates, privacy-scans, and checks these bytes against the recorded digest.
        src_ptex = _safe_pool_file(src_pool, rec["file"])
        return add_recipe(
            item_id,
            src_ptex,
            pool_dir=suite_pool,
            title=str(rec.get("title", item_id)),
            category=str(rec.get("category", "general")),
            description=str(rec.get("description", "")),
            tags=list(rec.get("tags", [])),
            tweakable_params=list(rec.get("tweakable_params", [])),
            provenance=str(rec.get("provenance", "validated_only")),
            source=rec.get("source"),
            overwrite=overwrite,
            expected_sha256=rec.get("sha256") or "",
        )
    if kind == "tip":
        tip = next((t for t in _load_index(src_pool, "tips")[1] if t["id"] == item_id), None)
        if not tip:
            raise PoolError(f"Tip {item_id!r} not found in {src_pool}")
        saved = add_tip(
            item_id,
            pool_dir=suite_pool,
            category=str(tip.get("category", "General")),
            tip_text=str(tip.get("tip", "")),
            tags=list(tip.get("tags", [])),
            source=tip.get("source"),
            overwrite=overwrite,
        )
        sync_tips_md(suite_pool=suite_pool, tips_md_path=tips_md_path)
        return saved
    raise PoolError(f"Unknown promote kind {kind!r}; expected recipe or tip")
