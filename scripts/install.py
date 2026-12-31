#!/usr/bin/env python3
"""Profile composer and lockfile verifier for Free to Win Skills (stdlib-only)."""

from __future__ import annotations

import argparse
import hashlib
import json
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = REPO_ROOT / "packs" / "profiles.json"
LOCKFILE_NAME = ".ftw-lock.json"
GUARD_REL = ".claude/hooks/class1_guard.py"
SETTINGS_REL = ".claude/settings.json"
LOCAL_SETTINGS_REL = ".claude/settings.local.json"
CREATE_ONCE_FILES = frozenset({"AGENTS.md", "CLAUDE.md"})
GUARD_MATCHER = "Bash|PowerShell|mcp__.*|Skill"
GUARD_COMMAND = 'python3 -B "${CLAUDE_PROJECT_DIR}/.claude/hooks/class1_guard.py"'
REQUIRED_DENY_RULES = ("Bash(*class1.py submit*)", "Bash(*media_router*submit*)")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _git_commit() -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return "unknown"
        commit = proc.stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        if dirty.returncode == 0 and dirty.stdout.strip():
            return f"{commit}-dirty"
        return commit
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _safe_rel(repo_path: str) -> Path:
    p = Path(repo_path)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(f"Unsafe manifest path: {repo_path!r}")
    resolved = (REPO_ROOT / p).resolve()
    try:
        resolved.relative_to(REPO_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(f"Manifest path escapes repo root: {repo_path!r}") from exc
    return resolved


def _check_target_root(raw_target: Path) -> Path:
    if raw_target.is_symlink():
        raise ValueError(f"refusing symlink target directory: {raw_target}")
    # Ensure no existing ancestor component is a non-directory file.
    for anc in (raw_target, *raw_target.parents):
        if anc.exists() and not anc.is_dir():
            raise ValueError(f"target path component is not a directory: {anc}")
    return raw_target.resolve(strict=False)


def _validate_target_path(target: Path, rel: str, *, expect_file: bool = True) -> Path:
    """Reject empty/'.', traversal, symlinks in any component, escape outside target, and file/dir type clashes."""
    if not isinstance(rel, str) or not rel:
        raise ValueError(f"Unsafe target relative path: {rel!r}")
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(f"Unsafe target relative path: {rel!r}")
    target_real = target.resolve(strict=False)

    cur = target
    parts = p.parts
    for idx, part in enumerate(parts):
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Refusing symlink in destination path: {cur.relative_to(target).as_posix()}")
        is_last = idx == len(parts) - 1
        if not is_last:
            if cur.exists() and not cur.is_dir():
                raise ValueError(f"Parent path is not a directory: {cur.relative_to(target).as_posix()}")
        elif expect_file and cur.exists() and cur.is_dir():
            raise ValueError(f"Destination path is a directory, expected file: {rel}")

    resolved = cur.resolve(strict=False)
    try:
        resolved.relative_to(target_real)
    except ValueError as exc:
        raise ValueError(f"Destination escapes target directory: {rel!r}") from exc
    return cur


def _collect_plan(manifest: dict[str, Any], profile_name: str) -> tuple[dict[str, tuple[bytes, bool]], list[Path]]:
    profiles = manifest.get("profiles", {})
    packs_def = manifest.get("packs", {})
    if profile_name not in profiles:
        raise ValueError(f"Unknown profile: {profile_name!r}")

    pack_names: list[str] = profiles[profile_name]["packs"]
    missing = [name for name in pack_names if name not in packs_def]
    if missing:
        raise ValueError(f"Profile {profile_name!r} is not ready; missing packs: {', '.join(missing)}")

    outputs: dict[str, tuple[bytes, bool]] = {}
    settings_templates: list[Path] = []

    def add_file(src: Path, dest_rel: str) -> None:
        if not src.is_file():
            raise ValueError(f"Declared source file missing: {src.relative_to(REPO_ROOT)}")
        p = Path(dest_rel)
        if p.is_absolute() or ".." in p.parts or not p.parts:
            raise ValueError(f"Unsafe destination path: {dest_rel!r}")
        mode = src.stat().st_mode
        is_exec = bool(mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH))
        outputs[dest_rel] = (src.read_bytes(), is_exec)

    def add_tree(src_dir: Path, dest_prefix: str) -> None:
        if not src_dir.is_dir():
            raise ValueError(f"Declared source directory missing: {src_dir.relative_to(REPO_ROOT)}")
        for fp in sorted(p for p in src_dir.rglob("*") if p.is_file()):
            if "__pycache__" in fp.parts or fp.suffix == ".pyc":
                continue
            rel = fp.relative_to(src_dir).as_posix()
            add_file(fp, f"{dest_prefix}/{rel}".removeprefix("./"))

    for pname in pack_names:
        spec = packs_def[pname]
        for rel in spec.get("rules", []):
            src = _safe_rel(rel)
            add_file(src, f".claude/rules/{src.name}")
        for rel in spec.get("agents", []):
            src = _safe_rel(rel)
            add_file(src, f".claude/agents/{src.name}")
        for rel in spec.get("hooks", []):
            src = _safe_rel(rel)
            add_file(src, f".claude/hooks/{src.name}")
        for rel in spec.get("data", []):
            src = _safe_rel(rel)
            add_file(src, f".claude/hooks/{src.name}")
        for rel in spec.get("notices", []):
            src = _safe_rel(rel)
            add_file(src, f".claude/{src.name}")
        for rel in spec.get("skills", []):
            src = _safe_rel(rel)
            add_tree(src, f".claude/skills/{src.name}")
        for rel in spec.get("tools", []):
            src = _safe_rel(rel)
            if src.is_dir():
                add_tree(src, f"tools/{src.name}")
            else:
                add_file(src, f"tools/{src.name}")
        if spec.get("kit"):
            add_tree(REPO_ROOT / "kit", ".")
        tpl = spec.get("settings_template")
        if tpl:
            src = _safe_rel(tpl)
            if not src.is_file():
                raise ValueError(f"Settings template missing: {tpl}")
            settings_templates.append(src)

    return outputs, settings_templates


def _check_settings_invariants(settings: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    if settings.get("disableAllHooks") is True:
        issues.append("disableAllHooks=true disables Free to Win's Class-1 guard")
    hooks = settings.get("hooks")
    if hooks is not None:
        if not isinstance(hooks, dict):
            issues.append("hooks must be a JSON object")
        elif "PermissionRequest" in hooks:
            issues.append("PermissionRequest hooks are forbidden")
    return issues


def _check_guard_active(settings: dict[str, Any]) -> list[str]:
    issues = _check_settings_invariants(settings)
    perms = settings.get("permissions")
    if not isinstance(perms, dict) or not isinstance(perms.get("deny"), list):
        issues.append("permissions.deny list is missing")
    else:
        deny = perms["deny"]
        for req in REQUIRED_DENY_RULES:
            if req not in deny:
                issues.append(f"permissions.deny missing required rule {req!r}")

    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        issues.append("hooks object missing")
        return issues
    pre_list = hooks.get("PreToolUse")
    if not isinstance(pre_list, list):
        issues.append("hooks.PreToolUse must be a list")
        return issues
    found = False
    for entry in pre_list:
        if not isinstance(entry, dict) or entry.get("matcher") != GUARD_MATCHER:
            continue
        entry_hooks = entry.get("hooks")
        if not isinstance(entry_hooks, list):
            continue
        for handler in entry_hooks:
            if (
                isinstance(handler, dict)
                and handler.get("type") == "command"
                and handler.get("command") == GUARD_COMMAND
                and handler.get("onFailure") == "block"
                and handler.get("async") is not True
                and "if" not in handler
            ):
                found = True
    if not found:
        issues.append("active class1_guard PreToolUse hook is missing or modified")
    return issues


def _extract_template_hooks(template: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    hooks = template.get("hooks")
    if not isinstance(hooks, dict):
        return items
    for event, entries in hooks.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            matcher = entry.get("matcher")
            for handler in entry.get("hooks", []) if isinstance(entry.get("hooks"), list) else []:
                if isinstance(handler, dict) and isinstance(handler.get("command"), str):
                    items.append({"event": event, "matcher": matcher, "command": handler["command"]})
    return items


def _all_non_meta_template_hooks(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for pname, spec in manifest.get("packs", {}).items():
        if pname == "meta":
            continue
        tpl = spec.get("settings_template")
        if not tpl:
            continue
        try:
            src = _safe_rel(tpl)
            data = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError, ValueError):
            continue
        if isinstance(data, dict):
            items.extend(_extract_template_hooks(data))
    return items


def _prune_managed_hooks(settings: dict[str, Any], managed: list[dict[str, Any]]) -> dict[str, Any]:
    if not managed:
        return settings
    targets = {
        (m.get("event"), m.get("matcher"), m.get("command"))
        for m in managed
        if isinstance(m, dict) and isinstance(m.get("event"), str) and isinstance(m.get("command"), str)
    }
    if not targets:
        return settings
    pruned = json.loads(json.dumps(settings))
    hooks = pruned.get("hooks")
    if not isinstance(hooks, dict):
        return pruned
    for event in list(hooks):
        entries = hooks[event]
        if not isinstance(entries, list):
            continue
        new_entries: list[Any] = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
                new_entries.append(entry)
                continue
            matcher = entry.get("matcher")
            kept_handlers = [
                h
                for h in entry["hooks"]
                if not (
                    isinstance(h, dict)
                    and isinstance(h.get("command"), str)
                    and (event, matcher, h["command"]) in targets
                )
            ]
            if kept_handlers:
                updated_entry = dict(entry)
                updated_entry["hooks"] = kept_handlers
                new_entries.append(updated_entry)
        if new_entries:
            hooks[event] = new_entries
        else:
            del hooks[event]
    return pruned


def _merge_settings(existing: dict[str, Any], template: dict[str, Any]) -> dict[str, Any]:
    conflict_issues = _check_settings_invariants(existing)
    if conflict_issues:
        raise ValueError("; ".join(conflict_issues))

    merged = json.loads(json.dumps(existing))

    tpl_perms = template.get("permissions", {})
    if isinstance(tpl_perms, dict):
        perms = merged.setdefault("permissions", {})
        if not isinstance(perms, dict):
            raise ValueError("existing permissions field must be a JSON object")
        for key in ("deny", "ask"):
            entries = tpl_perms.get(key, [])
            if not entries:
                continue
            cur = perms.setdefault(key, [])
            if not isinstance(cur, list):
                raise ValueError(f"existing permissions.{key} must be a list")
            for item in entries:
                if item not in cur:
                    cur.append(item)

    tpl_hooks = template.get("hooks", {})
    if isinstance(tpl_hooks, dict):
        hooks = merged.setdefault("hooks", {})
        if not isinstance(hooks, dict):
            raise ValueError("existing hooks field must be a JSON object")
        for event, entries in tpl_hooks.items():
            cur_list = hooks.setdefault(event, [])
            if not isinstance(cur_list, list):
                raise ValueError(f"existing hooks.{event} must be a list")
            for entry in entries:
                matcher = entry.get("matcher")
                tpl_handlers = entry.get("hooks", [])
                matching_existing = next(
                    (e for e in cur_list if isinstance(e, dict) and e.get("matcher") == matcher),
                    None,
                )
                if matching_existing is None:
                    cur_list.append(json.loads(json.dumps(entry)))
                    continue
                cur_handlers = matching_existing.setdefault("hooks", [])
                if not isinstance(cur_handlers, list):
                    raise ValueError(f"existing hooks.{event}[matcher={matcher!r}].hooks must be a list")
                for th in tpl_handlers:
                    is_guard = isinstance(th, dict) and "class1_guard.py" in str(th.get("command", ""))
                    if is_guard:
                        replaced = False
                        for idx, oh in enumerate(cur_handlers):
                            if isinstance(oh, dict) and "class1_guard.py" in str(oh.get("command", "")):
                                cur_handlers[idx] = json.loads(json.dumps(th))
                                replaced = True
                                break
                        if not replaced:
                            cur_handlers.append(json.loads(json.dumps(th)))
                    elif th not in cur_handlers:
                        cur_handlers.append(json.loads(json.dumps(th)))

    tpl_denied = template.get("deniedMcpServers", [])
    if tpl_denied:
        if not isinstance(tpl_denied, list):
            raise ValueError("template deniedMcpServers must be a list")
        cur_denied = merged.setdefault("deniedMcpServers", [])
        if not isinstance(cur_denied, list):
            raise ValueError("existing deniedMcpServers must be a list")
        for item in tpl_denied:
            if item not in cur_denied:
                cur_denied.append(json.loads(json.dumps(item)))

    tpl_overrides = template.get("skillOverrides", {})
    if tpl_overrides:
        if not isinstance(tpl_overrides, dict):
            raise ValueError("template skillOverrides must be a JSON object")
        cur_overrides = merged.setdefault("skillOverrides", {})
        if not isinstance(cur_overrides, dict):
            raise ValueError("existing skillOverrides must be a JSON object")
        for key, value in tpl_overrides.items():
            cur_overrides.setdefault(key, value)

    return merged


def cmd_list_profiles() -> int:
    manifest = _load_manifest()
    packs_def = manifest.get("packs", {})
    for name, info in manifest.get("profiles", {}).items():
        missing = [p for p in info["packs"] if p not in packs_def]
        status = "ready" if not missing else f"missing packs: {', '.join(missing)}"
        print(f"{name:15s} [{status}] — {info['description']}")
    return 0


def cmd_install(profile: str, target_str: str, force: bool) -> int:
    manifest = _load_manifest()
    try:
        outputs, settings_templates = _collect_plan(manifest, profile)
        target = _check_target_root(Path(target_str))
        lock_path = _validate_target_path(target, LOCKFILE_NAME)
        for rel in sorted(outputs):
            _validate_target_path(target, rel)
        settings_dest = _validate_target_path(target, SETTINGS_REL) if settings_templates else None
    except ValueError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2

    commit_id = _git_commit()

    old_files: dict[str, str] = {}
    old_managed_hooks: list[dict[str, Any]] | None = None
    had_lock = lock_path.exists()
    if had_lock:
        try:
            old_lock = json.loads(lock_path.read_text(encoding="utf-8"))
            if not isinstance(old_lock, dict) or not isinstance(old_lock.get("files"), dict):
                raise ValueError("lockfile must be a JSON object with 'files' map")
            old_files = old_lock["files"]
            raw_managed = old_lock.get("managed_hooks")
            if isinstance(raw_managed, list):
                old_managed_hooks = raw_managed
        except (OSError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            if not force:
                sys.stderr.write(f"ERROR: corrupt lockfile {LOCKFILE_NAME}: {exc}\n")
                return 2

    create_once: dict[str, tuple[bytes, bool]] = {}
    for rel in sorted(list(outputs)):
        if rel in CREATE_ONCE_FILES:
            create_once[rel] = outputs.pop(rel)

    for rel in sorted(outputs):
        dest = target / rel
        if dest.exists():
            cur_sha = _sha256_file(dest)
            expected_sha = old_files.get(rel)
            if expected_sha is None:
                if not force:
                    sys.stderr.write(f"ERROR: unmanaged file already exists: {rel} (use --force to overwrite)\n")
                    return 2
            elif cur_sha != expected_sha and not force:
                sys.stderr.write(f"ERROR: local edit detected in {rel} (use --force to overwrite)\n")
                return 2

    planned_keys = set(outputs.keys())
    if settings_templates:
        planned_keys.add(SETTINGS_REL)
    stale_to_remove: list[Path] = []
    for old_rel, old_sha in sorted(old_files.items()):
        if old_rel in planned_keys or old_rel in CREATE_ONCE_FILES:
            continue
        try:
            stale_path = _validate_target_path(target, old_rel)
        except ValueError as exc:
            sys.stderr.write(f"ERROR: unsafe stale path in lockfile: {exc}\n")
            return 2
        if stale_path.exists():
            if _sha256_file(stale_path) != old_sha and not force:
                sys.stderr.write(
                    f"ERROR: local edit in removed profile file {old_rel} (use --force to remove)\n"
                )
                return 2
            stale_to_remove.append(stale_path)

    merged_settings_bytes: bytes | None = None
    new_managed_hooks: list[dict[str, Any]] = []
    if settings_templates and settings_dest is not None:
        existing_settings: dict[str, Any] = {}
        if settings_dest.exists():
            try:
                loaded = json.loads(settings_dest.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                sys.stderr.write(f"ERROR: invalid existing {SETTINGS_REL}: {exc}\n")
                return 2
            if not isinstance(loaded, dict):
                sys.stderr.write(f"ERROR: existing {SETTINGS_REL} must be a JSON object\n")
                return 2
            existing_settings = loaded
        if had_lock:
            to_prune = old_managed_hooks if old_managed_hooks is not None else _all_non_meta_template_hooks(manifest)
            existing_settings = _prune_managed_hooks(existing_settings, to_prune)
        try:
            merged = existing_settings
            for tpl_path in settings_templates:
                tpl = json.loads(tpl_path.read_text(encoding="utf-8"))
                new_managed_hooks.extend(_extract_template_hooks(tpl))
                merged = _merge_settings(merged, tpl)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
            sys.stderr.write(f"ERROR: cannot merge {SETTINGS_REL}: {exc}\n")
            return 2
        merged_settings_bytes = (json.dumps(merged, indent=2) + "\n").encode("utf-8")

    try:
        recorded: dict[str, str] = {}
        target.mkdir(parents=True, exist_ok=True)
        for rel, (content, is_exec) in sorted(outputs.items()):
            dest = target / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            if is_exec:
                dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            recorded[rel] = _sha256_bytes(content)

        for rel, (content, is_exec) in sorted(create_once.items()):
            dest = target / rel
            if dest.exists():
                if rel == "CLAUDE.md":
                    try:
                        existing_claude = dest.read_text(encoding="utf-8")
                    except (OSError, UnicodeDecodeError):
                        existing_claude = ""
                    if "@AGENTS.md" not in existing_claude:
                        sys.stderr.write(
                            "NOTE: kept existing CLAUDE.md (add '@AGENTS.md' to load AGENTS.md automatically)\n"
                        )
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            if is_exec:
                dest.chmod(dest.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        if merged_settings_bytes is not None and settings_dest is not None:
            settings_dest.parent.mkdir(parents=True, exist_ok=True)
            settings_dest.write_bytes(merged_settings_bytes)
            recorded[SETTINGS_REL] = _sha256_bytes(merged_settings_bytes)

        for stale_path in stale_to_remove:
            stale_path.unlink(missing_ok=True)

        lock_data = {
            "schema_version": 1,
            "suite_commit": commit_id,
            "profile": profile,
            "files": recorded,
            "managed_hooks": new_managed_hooks,
        }
        lock_path.write_text(json.dumps(lock_data, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        sys.stderr.write(f"ERROR: write failed: {exc}\n")
        return 2

    print(f"Installed profile {profile!r} ({len(recorded)} files) into {target}")
    return 0


def cmd_check(target_str: str) -> int:
    raw_target = Path(target_str)
    if raw_target.is_symlink() or not raw_target.is_dir():
        sys.stderr.write(f"FAIL: invalid target directory {target_str}\n")
        return 1
    target = raw_target.resolve()
    try:
        lock_path = _validate_target_path(target, LOCKFILE_NAME)
    except ValueError as exc:
        sys.stderr.write(f"FAIL: {exc}\n")
        return 1
    if not lock_path.is_file():
        sys.stderr.write(f"FAIL: missing {LOCKFILE_NAME} in {target}\n")
        return 1
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        sys.stderr.write(f"FAIL: unreadable {LOCKFILE_NAME}: {exc}\n")
        return 1
    if not isinstance(lock, dict):
        sys.stderr.write(f"FAIL: {LOCKFILE_NAME} must be a JSON object\n")
        return 1
    files = lock.get("files")
    if not isinstance(files, dict) or not files:
        sys.stderr.write(f"FAIL: {LOCKFILE_NAME} has no recorded files\n")
        return 1

    issues: list[str] = []
    # Always require the guard script and settings.json regardless of what lockfile claims.
    for mandatory in (GUARD_REL, SETTINGS_REL):
        if mandatory not in files:
            issues.append(f"MISSING_FROM_LOCK {mandatory}")

    for rel, expected in sorted(files.items()):
        try:
            dest = _validate_target_path(target, rel)
        except ValueError as exc:
            issues.append(f"UNSAFE {rel}: {exc}")
            continue
        if not dest.is_file():
            issues.append(f"MISSING {rel}")
        elif _sha256_file(dest) != expected:
            issues.append(f"DRIFTED {rel}")

    try:
        settings_path = _validate_target_path(target, SETTINGS_REL)
    except ValueError as exc:
        issues.append(f"UNSAFE {SETTINGS_REL}: {exc}")
        settings_path = None
    if settings_path is not None and not settings_path.is_file():
        issues.append(f"MISSING {SETTINGS_REL}")
    elif settings_path is not None:
        try:
            settings_data = json.loads(settings_path.read_text(encoding="utf-8"))
            if not isinstance(settings_data, dict):
                issues.append(f"INVALID {SETTINGS_REL}: not an object")
            else:
                for s_issue in _check_guard_active(settings_data):
                    issues.append(f"GUARD {s_issue}")
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            issues.append(f"INVALID {SETTINGS_REL}: {exc}")

    try:
        local_settings_path = _validate_target_path(target, LOCAL_SETTINGS_REL)
    except ValueError as exc:
        issues.append(f"UNSAFE {LOCAL_SETTINGS_REL}: {exc}")
        local_settings_path = None
    if local_settings_path is not None and local_settings_path.is_file():
        try:
            local_data = json.loads(local_settings_path.read_text(encoding="utf-8"))
            if not isinstance(local_data, dict):
                issues.append(f"INVALID {LOCAL_SETTINGS_REL}: not an object")
            else:
                for l_issue in _check_settings_invariants(local_data):
                    issues.append(f"GUARD_LOCAL {l_issue}")
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            issues.append(f"INVALID {LOCAL_SETTINGS_REL}: {exc}")

    if issues:
        for line in issues:
            sys.stderr.write(line + "\n")
        return 1
    print(f"OK: {len(files)} installed files match {LOCKFILE_NAME}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Free to Win Skills profile installer")
    parser.add_argument("--list-profiles", action="store_true", help="List available profiles and readiness")
    sub = parser.add_subparsers(dest="cmd")

    p_install = sub.add_parser("install", help="Install a profile into a target game repo")
    p_install.add_argument("--profile", required=True)
    p_install.add_argument("--target", required=True)
    p_install.add_argument("--force", action="store_true")

    p_check = sub.add_parser("check", help="Verify installed files against .ftw-lock.json")
    p_check.add_argument("--target", required=True)

    args = parser.parse_args(argv)
    if args.list_profiles:
        return cmd_list_profiles()
    if args.cmd == "install":
        return cmd_install(args.profile, args.target, args.force)
    if args.cmd == "check":
        return cmd_check(args.target)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
