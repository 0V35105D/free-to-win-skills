#!/usr/bin/env python3
"""Stdlib-only bundle validator and planted-fault mutation tests for Free to Win."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

VALID_SKILL_KEYS = frozenset(
    {
        "name",
        "description",
        "when_to_use",
        "argument-hint",
        "arguments",
        "disable-model-invocation",
        "user-invocable",
        "allowed-tools",
        "disallowed-tools",
        "model",
        "effort",
        "context",
        "agent",
        "background",
        "hooks",
        "paths",
        "shell",
        "metadata",
        "license",
        "compatibility",
    }
)

VALID_AGENT_KEYS = frozenset(
    {
        "name",
        "description",
        "tools",
        "disallowedTools",
        "model",
        "permissionMode",
        "maxTurns",
        "autoCompactWindow",
        "skills",
        "mcpServers",
        "hooks",
        "memory",
        "background",
        "omitClaudeMd",
        "effort",
        "isolation",
        "color",
        "initialPrompt",
        "experimental",
    }
)

VALID_RULE_KEYS = frozenset({"paths"})

MAX_DESC_CHARS = 200
MAX_SKILL_LINES = 140
MAX_LISTED_CHARS = 3000
MAX_HOOK_TIMEOUT = 30
REQUIRED_GUARD_MATCHER = "Bash|PowerShell|mcp__.*|Skill"
REQUIRED_GUARD_CMD = 'python3 -B "${CLAUDE_PROJECT_DIR}/.claude/hooks/class1_guard.py"'
REQUIRED_DENY_RULES = frozenset({"Bash(*class1.py submit*)", "Bash(*media_router*submit*)"})

RETICLE_RESERVED_PHRASES = (
    "before building",
    "brainstorm",
    "grill",
    "design decisions",
    "requirements",
    "implementation spec",
    "execution plan",
    "questionnaire",
    "approved plan",
    "implement tasks",
    "pre-flight",
    "review cap",
    "closeout",
    "code changes",
    "bugfix",
    "bugfixes",
    "with tests",
    "red-green",
    "seam",
    "seams",
    "bug",
    "bugs",
    "flaky",
    "root cause",
    "verify",
    "empirical",
    "module boundaries",
    "adr",
    "adrs",
    "refactor",
    "refactors",
    "domain vocabulary",
    "friction",
    "observation",
    "observations",
)

CLAUDE_BUNDLED_NAMES = frozenset(
    {"design", "run", "verify", "debug", "review", "batch", "motion", "ship", "steward"}
)
ALLOWED_PREFIXED_BUNDLED_NAMES = frozenset({"game-verify"})

PAID_HOST_RE = re.compile(
    r"(?i)(?<![a-z0-9])(?:"
    + "|".join(
        re.escape(h)
        for h in (
            "api." + "openai.com",
            "openai." + "azure.com",
            "openrouter." + "ai",
            "generativelanguage." + "googleapis.com",
            "aiplatform." + "googleapis.com",
            "api." + "x.ai",
            "fal." + "run",
            "queue.fal." + "run",
            "rest.alpha.fal." + "ai",
            "gateway.fal." + "ai",
            "api." + "meshy.ai",
            "ark.ap-southeast." + "bytepluses.com",
            "ark.cn-beijing." + "volces.com",
            "api." + "suno.ai",
            "studio-api.prod." + "suno.com",
            "api." + "elevenlabs.io",
            "api." + "replicate.com",
            "api." + "stability.ai",
            "api." + "runwayml.com",
            "api.dev." + "runwayml.com",
            "api." + "lumaai.ai",
            "api." + "bfl.ai",
            "api." + "ideogram.ai",
            "api." + "anthropic.com",
            "api." + "sprixen.com",
            "api." + "voidless.ai",
        )
    )
    + r")(?![a-z0-9])"
)

# Godot node paths share the "/root/" prefix: PascalCase nodes and Material Maker's mm_renderer are not home paths.
UNIX_HOME_RE = re.compile(
    r"(?:/" + r"home|/" + r"Users)/[A-Za-z0-9._-]+|/" + r"root/(?!mm_renderer\b)(?:[a-z0-9._-][A-Za-z0-9._-]*"
    r"|(?:Documents|Desktop|Downloads|Library|Pictures|Videos|Music|Public|Templates|Projects|Work|Private|Secrets)\b"
    r"|[A-Z][A-Za-z0-9._-]*/[a-z0-9._-][A-Za-z0-9._-]*)"
)
WINDOWS_USER_RE = re.compile(r"(?:[A-Z]:|\\{2,4}[^\\/\s\"']+)[\\/]{1,2}Users[\\/]{1,2}", re.IGNORECASE)
# Start-anchored for linear time; the domain is a lookahead so a skipped asset name (icon@2x.png) cannot hide an email.
EMAIL_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@(?=([A-Za-z0-9.-]+\.[A-Za-z]{2,}))")
ASSET_SCALE_RE = re.compile(r"^@\d+x\.(?:png|jpe?g|webp|svg|avif|gif)$", re.IGNORECASE)
API_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{8,}"
    r"|AIza[0-9A-Za-z_-]{10,}"
    r"|fal_(?:key_)?[A-Za-z0-9]{16,}"
    r"|msy_[A-Za-z0-9_-]{8,}"
    r"|gh[po]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|hf_[A-Za-z0-9]{16,}"
    r"|sk_live_[A-Za-z0-9]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|r8_[A-Za-z0-9]{16,}"
    r"|xai-[A-Za-z0-9]{16,}"
    r")"
)
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
SHA40_RE = re.compile(r"\b[0-9a-f]{40}\b")
PERMISSIVE_LICENSE_RE = re.compile(r"\b(?:MIT|Apache-2\.0|BSD(?:-\d-Clause)?)\b")
COPYLEFT_LICENSE_RE = re.compile(
    r"\b(?:(?:A|L)?GPL(?:[-v ]*\d+(?:\.\d+)?)?|MPL(?:-\d+(?:\.\d+)?)?|CC-BY-SA(?:-\d+(?:\.\d+)?)?|General\s+Public\s+License)\b",
    re.IGNORECASE,
)
BLOCK_SCALAR_RE = re.compile(r"^[>|][+-]?\d*$")
SCAN_TEXT_SUFFIXES = frozenset(
    {
        ".md",
        ".json",
        ".py",
        ".sh",
        ".ts",
        ".tsx",
        ".js",
        ".mjs",
        ".gd",
        ".gdshader",
        ".tscn",
        ".tres",
        ".toml",
        ".txt",
        ".yaml",
        ".yml",
        ".cfg",
        ".ini",
        ".html",
        ".css",
        ".svg",
        ".ptex",
    }
)


def _strip_inline_comment(raw: str) -> str:
    in_quote: str | None = None
    for idx, ch in enumerate(raw):
        if in_quote:
            if ch == in_quote:
                in_quote = None
        elif ch in ("'", '"'):
            in_quote = ch
        elif ch == "#" and (idx == 0 or raw[idx - 1].isspace()):
            return raw[:idx].rstrip()
    return raw.strip()


def _split_top_level(inner: str, sep: str = ",") -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    in_quote: str | None = None
    brace_depth = 0
    bracket_depth = 0
    for ch in inner:
        if in_quote:
            buf.append(ch)
            if ch == in_quote:
                in_quote = None
            continue
        if ch in ("'", '"'):
            in_quote = ch
            buf.append(ch)
        elif ch == "{":
            brace_depth += 1
            buf.append(ch)
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
            buf.append(ch)
        elif ch == "[":
            bracket_depth += 1
            buf.append(ch)
        elif ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            buf.append(ch)
        elif ch == sep and brace_depth == 0 and bracket_depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf or parts:
        tail = "".join(buf).strip()
        if tail:
            parts.append(tail)
    return parts


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _parse_scalar(raw: str) -> Any:
    s = _strip_inline_comment(raw)
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if s.lower() in ("null", "~", ""):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in _split_top_level(inner)]
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out: dict[str, Any] = {}
        for pair in _split_top_level(inner):
            if ":" in pair:
                k, v = pair.split(":", 1)
                out[_strip_quotes(k)] = _parse_scalar(v)
        return out
    return _strip_quotes(s)


def parse_frontmatter(text: str, *, required: bool = True) -> tuple[dict[str, Any], str, list[str]]:
    """Parse YAML frontmatter supporting block scalars, unindented/indented lists, flow lists/maps, and comments."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        if required:
            return {}, text, ["missing opening '---' frontmatter delimiter"]
        return {}, text, []
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}, text, ["missing closing '---' frontmatter delimiter"]

    data: dict[str, Any] = {}
    errors: list[str] = []
    i = 1
    while i < end_idx:
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if ":" not in line:
            errors.append(f"invalid frontmatter line: {line!r}")
            i += 1
            continue
        key, rest = line.split(":", 1)
        key = key.strip()
        if key in data:
            errors.append(f"duplicate frontmatter key {key!r}")
        val_raw = _strip_inline_comment(rest)
        base_indent = len(line) - len(line.lstrip(" "))

        if BLOCK_SCALAR_RE.match(val_raw):
            fold = val_raw.startswith(">")
            block_lines: list[str] = []
            i += 1
            block_indent: int | None = None
            while i < end_idx:
                nxt = lines[i]
                if not nxt.strip():
                    block_lines.append("")
                    i += 1
                    continue
                nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                if nxt_indent <= base_indent:
                    break
                if block_indent is None:
                    block_indent = nxt_indent
                block_lines.append(nxt.strip() if fold else nxt[min(block_indent, nxt_indent) :])
                i += 1
            if fold:
                data[key] = " ".join(part for part in block_lines if part != "").strip()
            else:
                data[key] = "\n".join(block_lines).rstrip("\n")
            continue

        if val_raw == "":
            items: list[Any] = []
            mapping: dict[str, Any] = {}
            map_indent: int | None = None
            last_map_key: str | None = None
            i += 1
            while i < end_idx:
                nxt = lines[i]
                nxt_stripped = nxt.strip()
                if not nxt_stripped or nxt_stripped.startswith("#"):
                    i += 1
                    continue
                nxt_indent = len(nxt) - len(nxt.lstrip(" "))
                if nxt_stripped.startswith("- "):
                    if mapping and last_map_key is not None and map_indent is not None and nxt_indent >= map_indent:
                        cur_val = mapping[last_map_key]
                        if cur_val in ("", None):
                            mapping[last_map_key] = [_parse_scalar(nxt_stripped[2:])]
                            i += 1
                            continue
                        if isinstance(cur_val, list):
                            cur_val.append(_parse_scalar(nxt_stripped[2:]))
                            i += 1
                            continue
                    if mapping:
                        errors.append(f"invalid frontmatter: mixed mapping and list under {key!r}")
                        i += 1
                        continue
                    if nxt_indent < base_indent:
                        break
                    items.append(_parse_scalar(nxt_stripped[2:]))
                    i += 1
                    continue
                if nxt_indent <= base_indent:
                    break
                if items:
                    errors.append(f"invalid frontmatter: mixed list and mapping under {key!r}")
                    i += 1
                    continue
                if ":" in nxt_stripped:
                    subk, subv = nxt_stripped.split(":", 1)
                    subk_clean = subk.strip()
                    if subk_clean in mapping:
                        errors.append(f"duplicate nested frontmatter key {subk_clean!r} under {key!r}")
                    mapping[subk_clean] = _parse_scalar(subv)
                    map_indent = nxt_indent
                    last_map_key = subk_clean
                else:
                    errors.append(f"invalid nested frontmatter line: {nxt!r}")
                i += 1
            if mapping:
                data[key] = mapping
            elif items:
                data[key] = items
            else:
                data[key] = ""
            continue

        data[key] = _parse_scalar(val_raw)
        i += 1

    body = "\n".join(lines[end_idx + 1 :])
    return data, body, errors


def _check_phrase_collisions(label: str, text: str) -> list[str]:
    lowered = text.lower()
    errs: list[str] = []
    for phrase in RETICLE_RESERVED_PHRASES:
        pattern = r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])"
        if re.search(pattern, lowered):
            errs.append(f"{label}: contains reserved Reticle phrase {phrase!r}")
    return errs


def _check_reference_index(skill_dir: Path, label: str, *, skill_name: str) -> list[str]:
    refs_dir = skill_dir / "references"
    if not refs_dir.is_dir():
        return []
    index_path = refs_dir / "INDEX.md"
    if not index_path.is_file():
        return [f"{label}: missing references/INDEX.md"]
    errs: list[str] = []
    refs_real = refs_dir.resolve()
    index_text = index_path.read_text(encoding="utf-8")
    indexed: set[str] = set()
    for m in LINK_RE.finditer(index_text):
        tgt = m.group(1).split("#")[0].strip()
        if tgt.startswith(("http://", "https://", "#")) or not tgt:
            continue
        rel = tgt.removeprefix("./")
        resolved = (refs_dir / rel).resolve()
        try:
            rel_inside = resolved.relative_to(refs_real).as_posix()
        except ValueError:
            errs.append(f"{label}: INDEX.md link {tgt!r} escapes references/")
            continue
        indexed.add(rel_inside)
        if not resolved.is_file():
            errs.append(f"{label}: orphan INDEX.md entry {rel!r} (file missing)")

    actual_files = sorted(p for p in refs_dir.rglob("*.md") if p.name != "INDEX.md")
    actual: set[str] = set()
    for p in actual_files:
        rel_p = p.relative_to(refs_dir).as_posix()
        parts = Path(rel_p).parts
        allowed_depth = 2 if (skill_name == "game-genres" and len(parts) == 2 and parts[0] == "genres") else 1
        if len(parts) > allowed_depth:
            errs.append(f"{label}: reference {rel_p!r} nested deeper than allowed ({allowed_depth} level)")
        actual.add(rel_p)

    for missing in sorted(actual - indexed):
        errs.append(f"{label}: reference file {missing!r} missing from references/INDEX.md")
    return errs


def _validate_skill_dir(skill_dir: Path, label: str) -> tuple[list[str], str | None, int, bool]:
    errs: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return [f"{label}: missing SKILL.md"], None, 0, False
    text = skill_md.read_text(encoding="utf-8")
    line_count = len(text.splitlines())
    if line_count > MAX_SKILL_LINES:
        errs.append(f"{label}: SKILL.md has {line_count} lines (max {MAX_SKILL_LINES})")

    fm, _body, fm_errs = parse_frontmatter(text, required=True)
    errs.extend(f"{label}: {e}" for e in fm_errs)

    if "tools" in fm:
        errs.append(f"{label}: skill uses 'tools' (use 'allowed-tools' instead)")
    for key in sorted(fm.keys()):
        if key not in VALID_SKILL_KEYS:
            errs.append(f"{label}: unknown skill frontmatter key {key!r}")

    name = fm.get("name")
    if not isinstance(name, str) or not name:
        errs.append(f"{label}: missing 'name' field")
        name_str = skill_dir.name
    else:
        name_str = name
        if name != skill_dir.name:
            errs.append(f"{label}: name {name!r} does not match folder {skill_dir.name!r}")
        if not name.startswith("game-"):
            errs.append(f"{label}: skill name {name!r} must start with 'game-'")
        bare = name.removeprefix("game-")
        if name in CLAUDE_BUNDLED_NAMES or (
            bare in CLAUDE_BUNDLED_NAMES and name not in ALLOWED_PREFIXED_BUNDLED_NAMES
        ):
            errs.append(f"{label}: skill name {name!r} collides with Claude bundled name")

    desc = fm.get("description") or ""
    when = fm.get("when_to_use") or ""
    desc_str = desc if isinstance(desc, str) else ""
    when_str = when if isinstance(when, str) else ""
    if not desc_str:
        errs.append(f"{label}: missing 'description' field")
    listed_text = f"{desc_str} {when_str}".strip()
    listed_len = len(desc_str) + len(when_str)
    if listed_len > MAX_DESC_CHARS:
        errs.append(f"{label}: description+when_to_use is {listed_len} chars (max {MAX_DESC_CHARS})")
    errs.extend(_check_phrase_collisions(label, listed_text))

    if fm.get("context") == "fork" and (skill_dir / "references").is_dir():
        errs.append(f"{label}: router/reference skill must not set context: fork")

    disabled = fm.get("disable-model-invocation") is True
    metadata = fm.get("metadata")
    is_class1 = name_str == "game-paid-media" or (
        isinstance(metadata, dict) and str(metadata.get("class")) == "1"
    )
    if is_class1:
        if not disabled:
            errs.append(f"{label}: Class-1 skill must set disable-model-invocation: true")
        allowed_tools = fm.get("allowed-tools")
        allowed_str = json.dumps(allowed_tools) if allowed_tools is not None else ""
        if "bash" in allowed_str.lower() or "powershell" in allowed_str.lower():
            errs.append(f"{label}: Class-1 skill must not grant Bash in allowed-tools")

    errs.extend(_check_reference_index(skill_dir, label, skill_name=name_str))
    return errs, name_str, 0 if disabled else listed_len, not disabled


def _validate_agent_file(agent_path: Path, label: str) -> tuple[list[str], str | None]:
    text = agent_path.read_text(encoding="utf-8")
    fm, _body, fm_errs = parse_frontmatter(text, required=True)
    errs = [f"{label}: {e}" for e in fm_errs]
    if "allowedTools" in fm:
        errs.append(f"{label}: subagent uses invalid 'allowedTools' (use 'tools')")
    for key in sorted(fm.keys()):
        if key not in VALID_AGENT_KEYS:
            errs.append(f"{label}: unknown subagent frontmatter key {key!r}")
    name = fm.get("name")
    if not isinstance(name, str) or not name:
        errs.append(f"{label}: missing 'name' field")
        name_val = None
    else:
        name_val = name
    desc = fm.get("description")
    if not isinstance(desc, str) or not desc:
        errs.append(f"{label}: missing 'description' field")
    else:
        errs.extend(_check_phrase_collisions(label, desc))
    return errs, name_val


def _validate_rule_file(rule_path: Path, label: str) -> list[str]:
    text = rule_path.read_text(encoding="utf-8")
    fm, _body, fm_errs = parse_frontmatter(text, required=False)
    errs = [f"{label}: {e}" for e in fm_errs]
    for key in sorted(fm.keys()):
        if key not in VALID_RULE_KEYS:
            errs.append(f"{label}: unknown rule frontmatter key {key!r}")
    if "paths" in fm and not isinstance(fm["paths"], list):
        errs.append(f"{label}: rule 'paths' must be a list")
    return errs


def _validate_settings_json(
    settings_path: Path,
    label: str,
    *,
    require_guard: bool = True,
    repo_root: Path | None = None,
) -> list[str]:
    errs: list[str] = []
    try:
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"{label}: invalid JSON ({exc})"]
    if not isinstance(data, dict):
        return [f"{label}: settings must be a JSON object"]
    if data.get("disableAllHooks") is True:
        errs.append(f"{label}: disableAllHooks must not be true")

    perms = data.get("permissions")
    if perms is None:
        if require_guard:
            errs.append(f"{label}: missing permissions block")
    elif not isinstance(perms, dict):
        errs.append(f"{label}: permissions must be an object")
    else:
        allow = perms.get("allow")
        if allow is not None:
            if not isinstance(allow, list):
                errs.append(f"{label}: permissions.allow must be a list")
            else:
                for bad in ("Bash(*)", "PowerShell(*)"):
                    if bad in allow:
                        errs.append(f"{label}: permissions.allow must not include {bad!r}")
        if require_guard:
            deny = perms.get("deny")
            if not isinstance(deny, list):
                errs.append(f"{label}: missing permissions.deny list")
            else:
                for req in sorted(REQUIRED_DENY_RULES):
                    if req not in deny:
                        errs.append(f"{label}: permissions.deny missing required rule {req!r}")

    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return errs + [f"{label}: hooks must be an object"]
    if "PermissionRequest" in hooks:
        errs.append(f"{label}: PermissionRequest hooks are forbidden")

    for event, entries in hooks.items():
        if not isinstance(entries, list):
            errs.append(f"{label}: hooks.{event} must be a list")
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                errs.append(f"{label}: hooks.{event} entry must be an object")
                continue
            handlers = entry.get("hooks")
            if not isinstance(handlers, list) or not handlers:
                errs.append(f"{label}: hooks.{event} entry must have non-empty 'hooks' list")
                continue
            for h in handlers:
                if not isinstance(h, dict):
                    errs.append(f"{label}: hooks.{event} handler must be an object")
                    continue
                htype = h.get("type")
                if not isinstance(htype, str) or not htype:
                    errs.append(f"{label}: hooks.{event} handler missing string 'type'")
                hcmd = h.get("command")
                if htype == "command":
                    if not isinstance(hcmd, str) or not hcmd.strip():
                        errs.append(f"{label}: hooks.{event} command handler missing 'command'")
                    elif repo_root is not None:
                        for m in re.finditer(r"\$\{CLAUDE_PROJECT_DIR\}/scripts/([A-Za-z0-9._-]+)", hcmd):
                            sname = m.group(1)
                            if not (
                                (repo_root / "kit" / "scripts" / sname).is_file()
                                or (repo_root / "scripts" / sname).is_file()
                            ):
                                errs.append(f"{label}: hooks.{event} references missing script {sname!r}")
                timeout = h.get("timeout")
                if timeout is not None and (not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0):
                    errs.append(f"{label}: hooks.{event} handler timeout must be a positive integer")

    if not require_guard:
        return errs

    pre_entries = hooks.get("PreToolUse", [])
    found_valid_guard = False
    for entry in pre_entries if isinstance(pre_entries, list) else []:
        if not isinstance(entry, dict):
            continue
        matcher = entry.get("matcher")
        for h in entry.get("hooks", []) if isinstance(entry.get("hooks"), list) else []:
            if not isinstance(h, dict):
                continue
            cmd = str(h.get("command", ""))
            if "class1_guard.py" in cmd:
                hook_ok = True
                if matcher != REQUIRED_GUARD_MATCHER:
                    errs.append(f"{label}: class1_guard matcher must be {REQUIRED_GUARD_MATCHER!r}, got {matcher!r}")
                    hook_ok = False
                if h.get("type") != "command":
                    errs.append(f"{label}: class1_guard hook type must be 'command'")
                    hook_ok = False
                if cmd != REQUIRED_GUARD_CMD:
                    errs.append(f"{label}: class1_guard command must equal {REQUIRED_GUARD_CMD!r}")
                    hook_ok = False
                if "if" in h:
                    errs.append(f"{label}: class1_guard hook must not set conditional 'if'")
                    hook_ok = False
                if h.get("async") is True:
                    errs.append(f"{label}: class1_guard hook must not be async")
                    hook_ok = False
                if h.get("onFailure") != "block":
                    errs.append(f"{label}: class1_guard hook must set onFailure='block'")
                    hook_ok = False
                timeout = h.get("timeout")
                if not isinstance(timeout, int) or timeout <= 0 or timeout > MAX_HOOK_TIMEOUT:
                    errs.append(f"{label}: class1_guard hook timeout must be 1..{MAX_HOOK_TIMEOUT}s")
                    hook_ok = False
                if hook_ok:
                    found_valid_guard = True
    if not found_valid_guard and not any("class1_guard" in e for e in errs):
        errs.append(f"{label}: missing PreToolUse class1_guard.py hook")
    return errs


def _scan_paid_hosts(root: Path, *, exempt_suffix: str = "hooks/class1_guard.py") -> list[str]:
    errs: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel.endswith(exempt_suffix) or path.suffix not in SCAN_TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        m = PAID_HOST_RE.search(text)
        if m:
            errs.append(f"{rel}: paid host URL {m.group(0)!r} found outside class1_guard.py")
    return errs


def scan_privacy_text(text: str, label: str) -> list[str]:
    errs: list[str] = []
    for rx, kind in (
        (UNIX_HOME_RE, "local home path"),
        (WINDOWS_USER_RE, "Windows user path"),
        (API_KEY_RE, "API key prefix"),
    ):
        m = rx.search(text)
        if m:
            errs.append(f"{label}: contains {kind} ({m.group(0)!r})")
    for m in EMAIL_RE.finditer(text):
        hit = m.group(0) + m.group(1)
        if ASSET_SCALE_RE.match("@" + m.group(1)):
            continue
        errs.append(f"{label}: contains email address ({hit!r})")
        break
    return errs


def check_relative_links(md_path: Path, label: str) -> list[str]:
    errs: list[str] = []
    text = md_path.read_text(encoding="utf-8")
    for m in LINK_RE.finditer(text):
        raw_target = m.group(1).strip()
        if raw_target.startswith(("http://", "https://", "#", "mailto:")):
            continue
        path_part = raw_target.split("#")[0]
        if not path_part:
            continue
        if not (md_path.parent / path_part).resolve().exists():
            errs.append(f"{label}: broken relative link {raw_target!r}")
    return errs


def validate_third_party(path: Path) -> list[str]:
    errs: list[str] = []
    if not path.is_file():
        return ["THIRD-PARTY.md missing"]
    in_table = False
    seen_header = False
    row_count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("| Source |"):
            in_table = True
            seen_header = True
            continue
        if in_table:
            if not line.startswith("|"):
                in_table = False
                continue
            if line.startswith("| ---"):
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) < 4:
                errs.append(f"THIRD-PARTY.md: malformed row {line!r}")
                continue
            row_count += 1
            if not SHA40_RE.search(cols[1]):
                errs.append(f"THIRD-PARTY.md: row {cols[0]!r} missing 40-char commit SHA")
            if COPYLEFT_LICENSE_RE.search(cols[2]) or not PERMISSIVE_LICENSE_RE.search(cols[2]):
                errs.append(f"THIRD-PARTY.md: row {cols[0]!r} missing permissive licence")
    if not seen_header or row_count == 0:
        errs.append("THIRD-PARTY.md: no source rows found")
    return errs


def validate_claude_dir(claude_dir: Path) -> list[str]:
    errs: list[str] = []
    if not claude_dir.is_dir():
        return [f"{claude_dir}: directory not found"]
    seen_skills: set[str] = set()
    seen_agents: set[str] = set()
    total_listed = 0
    skills_dir = claude_dir / "skills"
    if skills_dir.is_dir():
        for sd in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
            s_errs, s_name, s_len, is_listed = _validate_skill_dir(sd, f"skills/{sd.name}")
            errs.extend(s_errs)
            if s_name:
                if s_name in seen_skills:
                    errs.append(f"duplicate skill name {s_name!r}")
                seen_skills.add(s_name)
            if is_listed:
                total_listed += s_len
    if total_listed > MAX_LISTED_CHARS:
        errs.append(f"total listed skill chars {total_listed} exceeds max {MAX_LISTED_CHARS}")

    agents_dir = claude_dir / "agents"
    if agents_dir.is_dir():
        for ap in sorted(agents_dir.glob("*.md")):
            a_errs, a_name = _validate_agent_file(ap, f"agents/{ap.name}")
            errs.extend(a_errs)
            if a_name:
                if a_name in seen_agents:
                    errs.append(f"duplicate agent name {a_name!r}")
                seen_agents.add(a_name)

    rules_dir = claude_dir / "rules"
    if rules_dir.is_dir():
        for rp in sorted(rules_dir.glob("*.md")):
            errs.extend(_validate_rule_file(rp, f"rules/{rp.name}"))

    settings = claude_dir / "settings.json"
    if not settings.is_file():
        errs.append("settings.json missing")
    else:
        errs.extend(_validate_settings_json(settings, "settings.json"))

    errs.extend(_scan_paid_hosts(claude_dir))
    return errs


def validate_pack_tree(
    packs_root: Path,
    *,
    repo_root: Path | None = None,
    require_meta_settings: bool = False,
) -> list[str]:
    errs: list[str] = []
    if not packs_root.is_dir():
        return [f"{packs_root}: directory not found"]

    seen_skills: set[str] = set()
    seen_agents: set[str] = set()
    total_listed = 0
    found_settings = False
    for pack_dir in sorted(p for p in packs_root.iterdir() if p.is_dir()):
        skills_dir = pack_dir / "skills"
        if skills_dir.is_dir():
            for sd in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
                label = f"{pack_dir.name}/skills/{sd.name}"
                s_errs, s_name, s_len, is_listed = _validate_skill_dir(sd, label)
                errs.extend(s_errs)
                if s_name:
                    if s_name in seen_skills:
                        errs.append(f"{label}: duplicate skill name {s_name!r}")
                    seen_skills.add(s_name)
                if is_listed:
                    total_listed += s_len

        agents_dir = pack_dir / "agents"
        if agents_dir.is_dir():
            for ap in sorted(agents_dir.glob("*.md")):
                a_errs, a_name = _validate_agent_file(ap, f"{pack_dir.name}/agents/{ap.name}")
                errs.extend(a_errs)
                if a_name:
                    if a_name in seen_agents:
                        errs.append(f"{pack_dir.name}/agents/{ap.name}: duplicate agent name {a_name!r}")
                    seen_agents.add(a_name)

        rules_dir = pack_dir / "rules"
        if rules_dir.is_dir():
            for rp in sorted(rules_dir.glob("*.md")):
                errs.extend(_validate_rule_file(rp, f"{pack_dir.name}/rules/{rp.name}"))

        settings_tpl = pack_dir / "settings.template.json"
        if settings_tpl.is_file():
            is_meta = pack_dir.name == "meta"
            if is_meta:
                found_settings = True
            errs.extend(
                _validate_settings_json(
                    settings_tpl,
                    f"{pack_dir.name}/settings.template.json",
                    require_guard=is_meta,
                    repo_root=repo_root,
                )
            )

    if require_meta_settings and not found_settings:
        errs.append("meta/settings.template.json is missing")

    if total_listed > MAX_LISTED_CHARS:
        errs.append(f"total listed skill chars {total_listed} exceeds max {MAX_LISTED_CHARS}")

    errs.extend(_scan_paid_hosts(packs_root))

    if repo_root is not None:
        errs.extend(validate_third_party(repo_root / "THIRD-PARTY.md"))
        md_targets: list[Path] = []
        for root_md in ("AGENTS.md", "README.md", "CONTEXT.md", "CONTRIBUTING.md"):
            p = repo_root / root_md
            if p.is_file():
                md_targets.append(p)
        for sub in ("docs", "packs"):
            sp = repo_root / sub
            if sp.is_dir():
                md_targets.extend(sorted(sp.rglob("*.md")))
        for md in md_targets:
            rel = md.relative_to(repo_root).as_posix()
            errs.extend(check_relative_links(md, rel))

        forbidden = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "-z", "--", "docs/research"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if forbidden.returncode != 0:
            errs.append(f"git ls-files docs/research failed (exit {forbidden.returncode})")
        elif forbidden.stdout:
            for raw_path in forbidden.stdout.split(b"\0"):
                if raw_path:
                    errs.append(f"forbidden tracked file under docs/research/: {raw_path.decode('utf-8', 'replace')}")

        ls = subprocess.run(
            ["git", "-C", str(repo_root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        if ls.returncode != 0:
            errs.append(f"git ls-files failed (exit {ls.returncode}): {ls.stderr.decode('utf-8', 'replace').strip()}")
        else:
            rels = sorted({p.decode("utf-8", "surrogateescape") for p in ls.stdout.split(b"\0") if p})
            for rel in rels:
                if rel.startswith("docs/research/"):
                    continue
                fp = repo_root / rel
                if not fp.is_file():
                    continue
                is_env = fp.name.startswith(".env")
                is_text_ext = fp.suffix.lower() in SCAN_TEXT_SUFFIXES or fp.suffix == ""
                if not (is_env or is_text_ext):
                    continue
                raw_bytes = fp.read_bytes()
                if b"\0" in raw_bytes:
                    continue
                try:
                    content = raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                errs.extend(scan_privacy_text(content, rel))
    return errs


def _write_skill(root: Path, pack: str, folder: str, frontmatter: str, body: str = "Body line.\n") -> Path:
    sd = root / pack / "skills" / folder
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "SKILL.md").write_text(f"---\n{frontmatter}\n---\n{body}", encoding="utf-8")
    return sd


def _valid_settings() -> dict[str, Any]:
    return {
        "permissions": {
            "deny": sorted(REQUIRED_DENY_RULES),
            "ask": ["Edit(/.claude/**)"],
        },
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": REQUIRED_GUARD_MATCHER,
                    "hooks": [
                        {
                            "type": "command",
                            "command": REQUIRED_GUARD_CMD,
                            "timeout": 5,
                            "onFailure": "block",
                        }
                    ],
                }
            ]
        },
    }


class TestBundle(unittest.TestCase):
    def test_real_repo_passes_clean(self) -> None:
        errors = validate_pack_tree(REPO_ROOT / "packs", repo_root=REPO_ROOT, require_meta_settings=True)
        self.assertEqual(errors, [], "Repo bundle errors:\n" + "\n".join(errors))

    def test_frontmatter_parser_edge_cases(self) -> None:
        sample = (
            "---\n"
            "paths:\n"
            '- "**/*.{ts,tsx}" # inline comment\n'
            '- "src/*.gd"\n'
            "metadata: {class: 1, tag: core}\n"
            "description: >+\n"
            "  First line\n"
            "  second line\n"
            "---\n"
        )
        fm, _body, errs = parse_frontmatter(sample, required=True)
        self.assertEqual(errs, [])
        self.assertEqual(fm["paths"], ["**/*.{ts,tsx}", "src/*.gd"])
        self.assertEqual(fm["metadata"], {"class": 1, "tag": "core"})
        self.assertEqual(fm["description"], "First line second line")

        nested_list = (
            "---\n"
            "name: game-vendor\n"
            "metadata:\n"
            "  class: 1\n"
            "  tags:\n"
            "    - paid\n"
            "    - audio\n"
            "---\n"
        )
        fm_nested, _, errs_nested = parse_frontmatter(nested_list, required=True)
        self.assertEqual(errs_nested, [])
        self.assertEqual(fm_nested["metadata"], {"class": 1, "tags": ["paid", "audio"]})

        dup_key = "---\nname: game-test\ndescription: " + ("a" * 220) + "\ndescription: short\n---\n"
        _, _, dup_errs = parse_frontmatter(dup_key, required=True)
        self.assertTrue(any("duplicate frontmatter key 'description'" in e for e in dup_errs))

        same_indent_list = "---\nm:\n  tags:\n  - a\n---\n"
        fm_sil, _, errs_sil = parse_frontmatter(same_indent_list, required=True)
        self.assertEqual(errs_sil, [])
        self.assertEqual(fm_sil["m"], {"tags": ["a"]})

        mixed = "---\nmetadata:\n  class: 1\n- stray\n---\n"
        _, _, mixed_errs = parse_frontmatter(mixed, required=True)
        self.assertTrue(any("mixed mapping and list" in e for e in mixed_errs))

    def test_mutation_unknown_skill_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(root, "p", "game-test", "name: game-test\ndescription: Sprite helper.\nbogusKey: 1")
            self.assertTrue(any("unknown skill frontmatter key 'bogusKey'" in e for e in validate_pack_tree(root)))

    def test_mutation_agent_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ap = root / "p" / "agents" / "judge.md"
            ap.parent.mkdir(parents=True)
            ap.write_text("---\nname: judge\ndescription: Judge.\nallowedTools: Read\n---\n", encoding="utf-8")
            self.assertTrue(any("invalid 'allowedTools'" in e for e in validate_pack_tree(root)))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "p" / "agents").mkdir(parents=True)
            (root / "p" / "agents" / "a.md").write_text(
                "---\nname: dup\ndescription: Finds bugs.\ntools: Read\n---\n", encoding="utf-8"
            )
            (root / "p" / "agents" / "b.md").write_text(
                "---\nname: dup\ndescription: Sprite judge.\ntools: Read\n---\n", encoding="utf-8"
            )
            errs = validate_pack_tree(root)
            self.assertTrue(any("reserved Reticle phrase 'bugs'" in e for e in errs))
            self.assertTrue(any("duplicate agent name 'dup'" in e for e in errs))

    def test_mutation_tools_in_skill_and_context_fork(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sd = _write_skill(
                root,
                "p",
                "game-test",
                "name: game-test\ndescription: Sprite helper.\ntools: Read\ncontext: fork",
            )
            (sd / "references").mkdir()
            (sd / "references" / "INDEX.md").write_text("# Index\n", encoding="utf-8")
            errs = validate_pack_tree(root)
            self.assertTrue(any("uses 'tools'" in e for e in errs))
            self.assertTrue(any("context: fork" in e for e in errs))

    def test_mutation_folded_description_over_200(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            long_desc = "  " + ("sprite " * 35)
            _write_skill(root, "p", "game-test", f"name: game-test\ndescription: >\n{long_desc}")
            self.assertTrue(any("max 200" in e for e in validate_pack_tree(root)))

    def test_mutation_skill_over_140_lines(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(root, "p", "game-test", "name: game-test\ndescription: Sprite helper.", "line\n" * 145)
            self.assertTrue(any("max 140" in e for e in validate_pack_tree(root)))

    def test_mutation_total_listed_chars_over_3000(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            desc = "A" * 190
            for idx in range(17):
                _write_skill(root, "p", f"game-s{idx}", f"name: game-s{idx}\ndescription: {desc}")
            self.assertTrue(any("total listed skill chars" in e for e in validate_pack_tree(root)))

    def test_mutation_reticle_phrase_and_bundled_name_and_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(root, "p", "game-check", "name: game-check\ndescription: Use before building scenes.")
            self.assertTrue(any("before building" in e for e in validate_pack_tree(root)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(root, "p", "game-design", "name: game-design\ndescription: Core loop notes.")
            self.assertTrue(any("bundled name" in e for e in validate_pack_tree(root)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(root, "p", "verify", "name: verify\ndescription: Godot screenshot helper.")
            errs = validate_pack_tree(root)
            self.assertTrue(any("must start with 'game-'" in e for e in errs))
            self.assertTrue(any("bundled name" in e for e in errs))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(root, "p", "game-verify", "name: game-verify\ndescription: Godot screenshot helper.")
            self.assertEqual(validate_pack_tree(root), [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(root, "p", "playtest", "name: playtest\ndescription: Playtest session helper.")
            self.assertTrue(any("must start with 'game-'" in e for e in validate_pack_tree(root)))

    def test_mutation_reference_index_parity_depth_and_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sd = _write_skill(root, "p", "game-test", "name: game-test\ndescription: Sprite helper.")
            refs = sd / "references"
            (refs / "deep").mkdir(parents=True)
            (refs / "INDEX.md").write_text("- [Ghost](ghost.md)\n- [Esc](../SKILL.md)\n", encoding="utf-8")
            (refs / "real.md").write_text("# Real\n", encoding="utf-8")
            (refs / "deep" / "too_deep.md").write_text("# Deep\n", encoding="utf-8")
            errs = validate_pack_tree(root)
            self.assertTrue(any("orphan INDEX.md entry 'ghost.md'" in e for e in errs))
            self.assertTrue(any("escapes references/" in e for e in errs))
            self.assertTrue(any("reference file 'real.md' missing" in e for e in errs))
            self.assertTrue(any("nested deeper than allowed" in e for e in errs))

    def test_mutation_class1_skill_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(
                root,
                "p",
                "game-vendor",
                "name: game-vendor\ndescription: Paid quote helper.\nmetadata: {class: 1}",
            )
            self.assertTrue(any("disable-model-invocation: true" in e for e in validate_pack_tree(root)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_skill(
                root,
                "p",
                "game-paid-media",
                "name: game-paid-media\ndescription: Paid quote helper.\ndisable-model-invocation: true\nallowed-tools:\n  - Bash",
            )
            self.assertTrue(any("must not grant Bash" in e for e in validate_pack_tree(root)))

    def test_mutation_hook_and_settings_config(self) -> None:
        for label, mut, expected in (
            (
                "async",
                lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].__setitem__("async", True),
                "must not be async",
            ),
            (
                "missing onFailure",
                lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].pop("onFailure"),
                "onFailure='block'",
            ),
            (
                "timeout too large",
                lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].__setitem__("timeout", 60),
                "timeout must be",
            ),
            (
                "wrong matcher",
                lambda d: d["hooks"]["PreToolUse"][0].__setitem__("matcher", "Bash"),
                "matcher must be",
            ),
            (
                "command bypass || true",
                lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].__setitem__(
                    "command", f"{REQUIRED_GUARD_CMD} || true"
                ),
                "command must equal",
            ),
            (
                "wrong hook type",
                lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].__setitem__("type", "prompt"),
                "type must be 'command'",
            ),
            (
                "conditional if on guard",
                lambda d: d["hooks"]["PreToolUse"][0]["hooks"][0].__setitem__("if", "Bash(git *)"),
                "conditional 'if'",
            ),
            (
                "permissions removed",
                lambda d: d.pop("permissions"),
                "missing permissions block",
            ),
            (
                "PermissionRequest",
                lambda d: d["hooks"].__setitem__("PermissionRequest", []),
                "PermissionRequest",
            ),
            (
                "disableAllHooks",
                lambda d: d.__setitem__("disableAllHooks", True),
                "disableAllHooks",
            ),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                cfg = _valid_settings()
                mut(cfg)
                sp = root / "meta" / "settings.template.json"
                sp.parent.mkdir(parents=True)
                sp.write_text(json.dumps(cfg), encoding="utf-8")
                self.assertTrue(any(expected in e for e in validate_pack_tree(root)))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "meta").mkdir()
            self.assertTrue(
                any("settings.template.json is missing" in e for e in validate_pack_tree(root, require_meta_settings=True))
            )

    def test_mutation_non_meta_settings_fragment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            sp = repo / "packs" / "godot-core" / "settings.template.json"
            sp.parent.mkdir(parents=True)
            (repo / "THIRD-PARTY.md").write_text(
                f"| Source | Commit | Licence | Status |\n| --- | --- | --- | --- |\n| ok | `{'a' * 40}` | MIT | ok |\n",
                encoding="utf-8",
            )
            sp.write_text(
                json.dumps(
                    {
                        "permissions": {"allow": ["Bash(*)"]},
                        "hooks": {
                            "SessionStart": [
                                {"hooks": [{"type": "command", "command": 'bash "${CLAUDE_PROJECT_DIR}/scripts/nope.sh"', "timeout": 5}]}
                            ]
                        },
                    }
                ),
                encoding="utf-8",
            )
            errs = validate_pack_tree(repo / "packs", repo_root=repo)
            self.assertTrue(any("permissions.allow must not include 'Bash(*)'" in e for e in errs), errs)
            self.assertTrue(any("missing script 'nope.sh'" in e for e in errs), errs)

            sp.write_text(json.dumps({"hooks": {"SessionStart": "x"}}), encoding="utf-8")
            errs2 = validate_pack_tree(repo / "packs", repo_root=repo)
            self.assertTrue(any("hooks.SessionStart must be a list" in e for e in errs2), errs2)

    def test_mutation_paid_host_outside_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host = "api." + "anthropic.com"
            ts_file = root / "p" / "helper.ts"
            ts_file.parent.mkdir(parents=True)
            ts_file.write_text(f"const u = 'https://{host}/v1';\n", encoding="utf-8")
            self.assertTrue(any("paid host URL" in e for e in validate_pack_tree(root)))

    def test_mutation_privacy_regexes_and_false_positives(self) -> None:
        win_paths = [
            "C:" + "\\Users\\" + "alice\\game",
            "c:" + "\\users\\" + "alice\\game",
            "c:" + "/users/" + "alice/x",
            "C:" + "/USERS/" + "alice/x",
            "\\\\" + "buildhost" + "\\Users\\" + "alice",
            json.dumps("\\\\" + "buildhost" + "\\users\\" + "alice"),
        ]
        email = "dev" + "@" + "example.org"
        home_paths = [
            "/" + "home/alice/file",
            "/" + "root/project/file",
            "/" + "root/.ssh",
            "/" + "root/Documents/private",
            "/" + "root/Desktop",
            "/" + "root/MyVault/secret.key",
        ]
        keys = [
            "sk-" + "1234567890",
            "sk-proj-" + "1234567890",
            "sk-ant-" + "1234567890",
            "ghp_" + "A1B2C3D4E5F6G7H8",
            "AKIA" + "IOSFODNN7EXAMPLE",
            "r8_" + "A1B2C3D4E5F6G7H8",
            "xai-" + "A1B2C3D4E5F6G7H8",
            "fal_" + "A1B2C3D4E5F6G7H8",
            "gho_" + "A1B2C3D4E5F6G7H8",
            "github_" + "pat_" + "A1B2C3D4E5_F6G7H8",
            "hf_" + "A1B2C3D4E5F6G7H8",
            "sk_" + "live_" + "A1B2C3D4E5F6G7H8",
        ]
        for win_path in win_paths:
            with self.subTest(win_path=win_path):
                self.assertTrue(any("Windows user path" in e for e in scan_privacy_text(win_path, "f")))
        for text in (email, "icon@2x.png_" + email):
            with self.subTest(email=text):
                self.assertTrue(any("email address" in e for e in scan_privacy_text(text, "f")))
        t0 = time.monotonic()
        self.assertEqual(scan_privacy_text("a" * 80_000, "f"), [])
        self.assertLess(time.monotonic() - t0, 0.5)
        for home_path in home_paths:
            with self.subTest(home_path=home_path):
                self.assertTrue(any("local home path" in e for e in scan_privacy_text(home_path, "f")))
        for k in keys:
            with self.subTest(key_prefix=k[:4]):
                self.assertTrue(any("API key prefix" in e for e in scan_privacy_text(k, "f")))

        self.assertEqual(scan_privacy_text("sprite@2x.png icon@3x.webp", "f"), [])
        self.assertEqual(scan_privacy_text("mcp__fal__run_model fal_client_subscribe", "f"), [])
        for node_path in ('get_node("/root/GameState")', '"/root/Main/Buy"', '"/root/mm_renderer"', '"/root/"'):
            with self.subTest(node_path=node_path):
                self.assertEqual(scan_privacy_text(node_path, "f"), [])

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            (repo / "packs").mkdir()
            (repo / "leak.ptex").write_text(json.dumps({"label": home_paths[0]}), encoding="utf-8")
            errs = validate_pack_tree(repo / "packs", repo_root=repo)
            self.assertTrue(any("leak.ptex: contains local home path" in e for e in errs), errs)

    def test_mutation_broken_relative_link_and_third_party(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            md = Path(tmp) / "doc.md"
            md.write_text("See [missing](nope.md).\n", encoding="utf-8")
            self.assertTrue(any("broken relative link" in e for e in check_relative_links(md, "doc.md")))

            tp = Path(tmp) / "THIRD-PARTY.md"
            for bad_lic in ("GPL-3.0 (was MIT)", "MIT AND GPLv3", "LGPLv2.1 + MIT", "MPL-2.0 and MIT", "CC-BY-SA MIT"):
                with self.subTest(bad_lic=bad_lic):
                    tp.write_text(
                        "| Source | Commit | Licence | Status |\n"
                        "| --- | --- | --- | --- |\n"
                        f"| bad | `abc` | {bad_lic} | test |\n",
                        encoding="utf-8",
                    )
                    errs = validate_third_party(tp)
                    self.assertTrue(any("40-char commit SHA" in e for e in errs))
                    self.assertTrue(any("permissive licence" in e for e in errs))

    def test_privacy_scan_unicode_env_and_tracked_research(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            (repo / "packs").mkdir()
            (repo / "THIRD-PARTY.md").write_text(
                "| Source | Commit | Licence | Status |\n"
                "| --- | --- | --- | --- |\n"
                f"| ok | `{'a' * 40}` | MIT | ok |\n",
                encoding="utf-8",
            )
            fake_key = "ghp_" + "A1B2C3D4E5F6G7H8"
            (repo / "café.md").write_text(fake_key, encoding="utf-8")
            (repo / ".env").write_text(f"TOKEN={fake_key}\n", encoding="utf-8")
            (repo / "LICENSE").write_text(fake_key, encoding="utf-8")
            (repo / "app.tsx").write_text(f"export const t = '{fake_key}';\n", encoding="utf-8")
            (repo / "docs" / "research").mkdir(parents=True)
            (repo / "docs" / "research" / "note.md").write_text("private\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-f", "docs/research/note.md"], check=True)
            errs = validate_pack_tree(repo / "packs", repo_root=repo)
            self.assertTrue(any("café.md" in e for e in errs), errs)
            self.assertTrue(any(".env" in e for e in errs), errs)
            self.assertTrue(any("LICENSE" in e for e in errs), errs)
            self.assertTrue(any("app.tsx" in e for e in errs), errs)
            self.assertTrue(any("forbidden tracked file under docs/research/" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
