#!/usr/bin/env python3
"""Fail-closed PreToolUse guard for spending: blocks, asks or allows by category.

Policy lives in guard_config.json next to this file (written by /game-setup-project). Without it the DEFAULT_POLICY
applies; an invalid file blocks every category until it is fixed. `class1.py submit` is blocked whatever it says.
`class1_guard.py --show` prints the policy in force.

Defense-in-depth layer (Layer 4). Credential isolation (no paid keys reachable
by agents) and TTY-only user-terminal `class1.py submit` remain the true
security boundary because shell text inspection cannot prevent arbitrary
script-file or variable-constructed HTTP calls.

Stdlib-only. Any parse error, unexpected tool, or exception
exits 2 with '[class1_guard] BLOCKED: ...' on stderr.
"""

from __future__ import annotations

import fnmatch
import html
import json
import re
import sys
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path
from typing import Any

CONFIG_NAME = "guard_config.json"
ACTIONS = ("block", "ask", "allow")
DEFAULT_POLICY = {
    "paid_apis": "block",  # image, video, audio, 3D and LLM APIs billed per call
    "domains_hosting": "block",  # domain registrars, cloud hosting and payment services
    "agent_clis": "ask",  # other coding agents, which use up subscription quota
    "other_mcp": "allow",  # every other MCP tool: left to Claude Code's own permissions
}

PAID_API_HOSTS = (
    "api.openai.com",
    "openai.azure.com",
    "openrouter.ai",
    "generativelanguage.googleapis.com",
    "aiplatform.googleapis.com",
    "api.x.ai",
    "fal.run",
    "queue.fal.run",
    "rest.alpha.fal.ai",
    "gateway.fal.ai",
    "api.meshy.ai",
    "ark.ap-southeast.bytepluses.com",
    "ark.cn-beijing.volces.com",
    "api.suno.ai",
    "studio-api.prod.suno.com",
    "api.elevenlabs.io",
    "api.replicate.com",
    "api.stability.ai",
    "api.runwayml.com",
    "api.dev.runwayml.com",
    "api.lumaai.ai",
    "api.bfl.ai",
    "api.ideogram.ai",
    "api.anthropic.com",
    "api.sprixen.com",
    "api.voidless.ai",
    "api.minimax.io",
    "api.tripo3d.ai",
    "api.pixellab.ai",
    "api.cloud.scenario.com",
    "cloud.leonardo.ai",
    "api.klingai.com",
    "api.mistral.ai",
    "api.deepseek.com",
    "api.groq.com",
    "api.together.xyz",
)
DOMAIN_HOSTING_HOSTS = (
    "api.godaddy.com",
    "api.namecheap.com",
    "api.porkbun.com",
    "api.gandi.net",
    "api.name.com",
    "api.dynadot.com",
    "api.cloudflare.com",
    "api.digitalocean.com",
    "api.hetzner.cloud",
    "api.heroku.com",
    "api.vercel.com",
    "api.netlify.com",
    "api.stripe.com",
)

# Escapes such as "\n", "\x2f" or "%2F" end in a character that would defeat PAID_HOST_RE's left boundary.
HOST_ESCAPE_RE = re.compile(r"%[0-9a-fA-F]{2}|\\+(?:x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)")
# %XX, then the backslash escapes of JSON, ES6 \u{...}, Bash $'...' and printf (whose %b octals take an extra leading 0).
HOST_DECODE_RE = re.compile(
    r"%([0-9a-fA-F]{2})"
    r"|\\(?:u\{0*([0-9a-fA-F]{1,6})\}|x\{0*([0-9a-fA-F]{1,6})\}|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|x([0-9a-fA-F]{1,2})|0?([0-3]?[0-7]{1,2})|(.))",
    re.DOTALL,
)

# Escapes of a Bash $'...' word; unlike HOST_DECODE_RE, "\n" decodes to a newline so it still separates commands.
ANSI_C_ESCAPE_RE = re.compile(
    r"\\(?:([0-7]{1,3})|x\{([0-9a-fA-F]+)\}?|x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|c(.)|(.))",
    re.DOTALL,
)
ANSI_C_CHARS = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
    "\\": "\\", "'": "'", '"': '"', "?": "?",
}  # fmt: skip

# The start of $'...'; a line continuation may split it.
ANSI_C_START_RE = re.compile(r"\$(?:\\\r?\n)*'")


def _host_re(hosts: tuple[str, ...]) -> re.Pattern[str]:
    longest_first = sorted(hosts, key=len, reverse=True)
    return re.compile(r"(?i)(?<![a-z0-9])(?:" + "|".join(re.escape(h) for h in longest_first) + r")(?![a-z0-9])")


NESTED_AGENT_BINS = frozenset(
    {"claude", "codex", "grok", "agy", "gemini", "opencode", "cursor-agent", "aider", "copilot", "amp", "droid", "qwen"}
)
PAID_API_BINS = frozenset({"fal", "fal-client", "replicate", "meshy", "elevenlabs", "runway"})
DOMAIN_HOSTING_BINS = frozenset(
    {
        "aws", "gcloud", "az", "doctl", "hcloud", "linode-cli", "flyctl", "fly", "heroku", "railway", "vercel",
        "netlify", "wrangler", "stripe", "godaddy", "namecheap", "porkbun", "terraform", "tofu", "pulumi",
    }
)  # fmt: skip
BIN_CATEGORIES = {
    **dict.fromkeys(NESTED_AGENT_BINS, "agent_clis"),
    **dict.fromkeys(PAID_API_BINS, "paid_apis"),
    **dict.fromkeys(DOMAIN_HOSTING_BINS, "domains_hosting"),
}
# Package names whose last part is not the command name.
PKG_BINS = {
    "@anthropic-ai/claude-code": "claude",
    "@google/gemini-cli": "gemini",
    "@qwen-code/qwen-code": "qwen",
    "opencode-ai": "opencode",
    "aider-chat": "aider",
}
INFO_FLAGS = frozenset({"--version", "-V", "-v", "--help", "-h", "help", "version"})
INFO_SUBCOMMANDS = frozenset(
    {("plugin", "list"), ("plugin", "validate"), ("mcp", "list"), ("login", "status"), ("auth", "status")}
)

# Commands that only read or print text, so a paid host in them is a mention and not a call.
TEXT_ONLY_BINS = frozenset({"grep", "egrep", "fgrep", "rg", "echo", "printf", "cat", "head", "tail", "wc", "ls", "cd", "true"})
TEXT_ONLY_GIT = frozenset({"add", "blame", "commit", "diff", "grep", "log", "show", "status"})
# Options that make a text-only command start another program.
RUNS_PROGRAM_RE = re.compile(r"--pre(?:=|$)|--hostname-bin|--open-files-in-pager|-O|--ext-diff|--textconv")

SHELL_BINS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "fish", "pwsh", "powershell"})
POSIX_SH_BINS = frozenset({"sh", "dash"})
POWERSHELL_BINS = frozenset({"pwsh", "powershell"})
PYTHON_BIN_RE = re.compile(r"^python(?:\d+(?:\.\d+)*)?(?:\.exe)?$", re.IGNORECASE)
PKG_RUNNERS = frozenset({"npx", "bunx", "uvx"})

OPERATORS_ORDERED = (
    "<<-",
    "<<<",
    "&>>",
    "&&",
    "||",
    "|&",
    ";;",
    "<<",
    ">>",
    "&>",
    "<>",
    ">&",
    "<&",
    ";",
    "|",
    "&",
    "(",
    ")",
    "<",
    ">",
)
PIPELINE_BOUNDARIES = frozenset({";", "&&", "||", "&", ";;"})
SEGMENT_OPS = frozenset({";", "&&", "||", "|", "|&", "&", ";;", "(", ")"})
REDIRECT_OPS = frozenset({"<", ">", ">>", "<>", ">&", "<&", "&>", "&>>", "<<<", "<<", "<<-"})
FD_NUM_PREFIX_RE = re.compile(r"^\d+$")
WRITE_OPS = frozenset({">", ">>", "<>", ">&", "&>", "&>>"})
# Redirecting to another stream or to /dev/null, as in "2>&1", changes no file.
HARMLESS_TARGET_RE = re.compile(r"\d+|-|/dev/null")
SHELL_KEYWORDS = frozenset(
    {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "in", "!", "coproc"}
)
# Reserved words of every supported shell that are followed by a command.
COMMAND_FOLLOWS_WORDS = frozenset({"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "esac"})
EMPTY_PARENS_RE = re.compile(r"\([ \t]*\)")
# What a quote or an early "}" inside ${...} must not span, because shells disagree on where it ends.
PARAM_QUOTE_AMBIGUOUS_RE = re.compile(r"[{}\"`\\]|\$\(")
PARAM_BRACE_AMBIGUOUS_RE = re.compile(r"[\s;|&()<>#\"'`\\$]")
SOURCE_BINS = frozenset({"source", "."})
STDIN_PATH_RE = re.compile(r"-|/dev/stdin|/dev/fd/\d+|/proc/[^/]+/fd/\d+")
SUDO_VALUE_LONG_FLAGS = (
    "--user",
    "--group",
    "--chdir",
    "--host",
    "--other-user",
    "--prompt",
    "--role",
    "--type",
    "--close-from",
    "--command-timeout",
    "--chroot",
)
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
TIMEOUT_NUM_RE = re.compile(r"^\d+(?:\.\d+)?[smhd]?$")

UPSTREAM_PAID_VERBS: dict[str, frozenset[str]] = {
    "cli_media": frozenset({"--execute"}),
    "generate_media": frozenset({"--execute", "batch", "resume"}),
    "route_media": frozenset({"image", "video"}),
    "master_still": frozenset({"generate", "edit"}),
    "sprite_set": frozenset({"run"}),
    "forge_doctor": frozenset({"--verify-route"}),
}

PYTHON_NESTED_CLI_RE = re.compile(r"(?i)\b(?:subprocess|os\.system|os\.popen|os\.exec\w*|pty\.spawn)\b")
PYTHON_AGENT_LIT_RE = re.compile(r"""(?i)['"](?:[^'"]*/)?(?:claude|codex|grok|agy|gemini|opencode|cursor-agent|aider|copilot|qwen)(?:['"]|\s)""")
PYTHON_CLASS1_REF_RE = re.compile(r"(?i)\b(?:class1(?:\.py)?|media_router)\b")

PAID_MCP_SEGMENTS = frozenset(
    {
        "fal",
        "meshy",
        "suno",
        "openai",
        "elevenlabs",
        "replicate",
        "runway",
        "luma",
        "stability",
        "sprixen",
        "voidless",
        "bfl",
        "ideogram",
        "openrouter",
        "tripo",
        "tripo3d",
        "pixellab",
        "minimax",
        "leonardo",
        "kling",
        "paid",
    }
)
DOMAIN_HOSTING_MCP_SEGMENTS = frozenset(
    {
        "domain", "domains", "registrar", "godaddy", "namecheap", "porkbun", "gandi", "cloudflare", "digitalocean",
        "hetzner", "heroku", "vercel", "netlify", "aws", "stripe", "paypal",
    }
)  # fmt: skip
AGENT_MCP_SEGMENTS = frozenset({"codex", "grok", "gemini"})

BLOCKED_SKILLS = frozenset({"fal-assets", "generate2dmedia", "meshy-3d"})
MAX_RECURSION_DEPTH = 6


@dataclass(frozen=True)
class Token:
    kind: str  # "WORD" | "OP" | "NEWLINE"
    value: str
    quoted: bool = False
    proc_subs: tuple[tuple[str, str], ...] = ()  # ("<" | ">", body) of each process substitution in the word


def block(reason: str) -> None:
    sys.stderr.write(f"[class1_guard] BLOCKED: {reason}\n")
    sys.exit(2)


def _load_policy(path: Path) -> tuple[dict[str, str], dict[str, str], str]:
    """Return (category actions, overrides, problem). A problem means every category blocks."""
    if not path.exists():
        return dict(DEFAULT_POLICY), {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("must be a JSON object")
        unknown = set(data) - set(DEFAULT_POLICY) - {"overrides"}
        if unknown:
            raise ValueError(f"unknown keys {sorted(unknown)}")
        overrides = data.get("overrides", {})
        if not isinstance(overrides, dict):
            raise ValueError("'overrides' must be a JSON object")
        policy = {**DEFAULT_POLICY, **{k: v for k, v in data.items() if k != "overrides"}}
        for key, action in [*policy.items(), *overrides.items()]:
            if action not in ACTIONS:
                raise ValueError(f"{key!r} must be one of {', '.join(ACTIONS)}")
        if any(len(key) < 2 or key == "mcp__" or key != key.strip() for key in overrides):
            raise ValueError("an override must name a host, a command or an mcp__server")
        return policy, {k.lower(): v for k, v in overrides.items()}, ""
    except (OSError, ValueError) as exc:
        return dict.fromkeys(DEFAULT_POLICY, "block"), {}, f"{CONFIG_NAME} is invalid ({exc})"


POLICY, OVERRIDES, POLICY_PROBLEM = _load_policy(Path(__file__).resolve().parent / CONFIG_NAME)
OVERRIDE_HOSTS = tuple(k for k in OVERRIDES if "." in k and not k.startswith("mcp__"))
PAID_HOST_RE = _host_re((*PAID_API_HOSTS, *DOMAIN_HOSTING_HOSTS, *OVERRIDE_HOSTS))
ASKS: list[str] = []


def _decide(category: str, reason: str, override: str | None = None) -> None:
    """Apply the override, or else the category's action. An "ask" waits: a later finding may still block."""
    action = override or POLICY[category]
    if action == "block":
        block(f"{reason} [{category}] " + (POLICY_PROBLEM or "Blocked by the project's guard settings; the user can change them with /game-setup-project."))
    if action == "ask" and reason not in ASKS:
        ASKS.append(reason)


def _decide_host(host: str, reason: str) -> None:
    host = host.lower()
    matches = [k for k in OVERRIDE_HOSTS if host == k or host.endswith("." + k)]
    category = "domains_hosting" if host in DOMAIN_HOSTING_HOSTS else "paid_apis"
    _decide(category, f"{reason} {host!r}", OVERRIDES[max(matches, key=len)] if matches else None)


def _decide_bin(name: str, reason: str) -> None:
    override = OVERRIDES.get(name)
    if override or name in BIN_CATEGORIES:
        _decide(BIN_CATEGORIES.get(name, "paid_apis"), reason, override)


def _is_info_call(args: list[str]) -> bool:
    if len(args) == 1:
        return args[0] in INFO_FLAGS
    return tuple(args[:2]) in INFO_SUBCOMMANDS or (len(args) == 2 and args[0].isalpha() and args[1] in ("--help", "-h"))


def _normalize_for_host_scan(text: str) -> str:
    return HOST_ESCAPE_RE.sub(" ", text)


def _decode_host_escape(m: re.Match[str]) -> str:
    percent, ubraced, xbraced, u4, u8, hex2, octal, char = m.groups()
    if char is not None:
        return " " if char in "abefnrtv" else char
    code = int(octal, 8) if octal is not None else int(percent or ubraced or xbraced or u4 or u8 or hex2, 16)
    return chr(code) if code <= sys.maxunicode else " "


def _decode_host_escapes(text: str) -> str:
    return HOST_DECODE_RE.sub(_decode_host_escape, text)


def _find_paid_hosts(text: str) -> list[str]:
    # Scan the raw text too: normalizing "\\api.x" also removes the "a".
    # Decode twice: JSON serialization or nested shell quoting doubles the backslashes.
    # HTML character references may wrap those escapes or be wrapped by them.
    decoded = _decode_host_escapes(text)
    unescaped = html.unescape(text)
    unescaped2 = html.unescape(unescaped)
    decoded_unescaped = _decode_host_escapes(unescaped)
    candidates = (
        text,
        _normalize_for_host_scan(text),
        decoded,
        _decode_host_escapes(decoded),
        unescaped,
        decoded_unescaped,
        html.unescape(decoded_unescaped),
        unescaped2,
        _decode_host_escapes(unescaped2),
        html.unescape(decoded),
    )
    found = (m.group(0).lower() for candidate in dict.fromkeys(candidates) for m in PAID_HOST_RE.finditer(candidate))
    return list(dict.fromkeys(found))


def _check_hosts(text: str, reason: str) -> None:
    for host in _find_paid_hosts(text):
        _decide_host(host, reason)


def _json_strings(value: Any) -> list[str]:
    """Collect every string key and value of a decoded JSON document."""
    found: list[str] = []
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            stack.extend(item)
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    return found


def _basename(token: str) -> str:
    cleaned = token.replace("\\", "/")
    return cleaned.rsplit("/", 1)[-1].lower()


def _stem(name: str) -> str:
    return name[:-3] if name.endswith(".py") else name


def _is_class1_script(name: str) -> bool:
    low = name.lower()
    stem = _stem(low)
    if stem in ("class1", "media_router"):
        return True
    if any(ch in low for ch in "*?["):
        lit_alnum = [c for c in re.sub(r"\[[^\]]*\]", "", stem) if c.isalnum()]
        if len(lit_alnum) >= 2 and (
            fnmatch.fnmatchcase("class1", stem)
            or fnmatch.fnmatchcase("class1.py", low)
            or fnmatch.fnmatchcase("media_router", stem)
            or fnmatch.fnmatchcase("media_router.py", low)
        ):
            return True
        if stem.startswith("class") or "media_router" in stem:
            return True
    return False


def _is_class1_path(tok: str) -> bool:
    cleaned = tok.replace("\\", "/").lower()
    base = cleaned.rsplit("/", 1)[-1]
    if _is_class1_script(base):
        return True
    if any(ch in base for ch in "*?["):
        dirs = cleaned.split("/")[:-1]
        if "media_router" in dirs and (
            fnmatch.fnmatchcase("class1.py", base) or fnmatch.fnmatchcase("class1", _stem(base))
        ):
            return True
    return False


def _has_shell_expansion(token: str) -> bool:
    return "$" in token or "`" in token


def _decode_ansi_c_escape(m: re.Match[str]) -> str:
    octal, braced, hex2, u4, u8, ctrl, char = m.groups()
    if ctrl is not None:
        # Bash yields a control character, zsh drops the backslash: keep whichever reading can matter.
        code = ord(ctrl) & 0x1F
        return chr(code) if code in (0, 9, 10) else "c" + ctrl
    if char is not None:
        # Bash keeps the backslash of an unknown escape, zsh drops it ($'c\laude' runs claude).
        return ANSI_C_CHARS.get(char, char if char.isalnum() else "\\" + char)
    if u4 or u8:
        code = int(u4 or u8, 16)
        return chr(code) if code <= sys.maxunicode else "\ufffd"
    return chr((int(octal, 8) if octal else int(braced or hex2, 16)) & 0xFF)


def _read_ansi_c_quote(src: str, start: int) -> tuple[str, int]:
    """Read starting just after "$'" until the first unescaped quote; return the decoded text."""
    i = start
    n = len(src)
    while i < n and src[i] != "'":
        i += 2 if src[i] == "\\" else 1
    if i >= n:
        block("unclosed ANSI-C quote")
    text = ANSI_C_ESCAPE_RE.sub(_decode_ansi_c_escape, src[start:i])
    text, nul, hidden = text.partition("\0")
    if nul and hidden:
        block("text after a NUL in an ANSI-C quote (shells disagree on it)")
    return text, i + 1


def _skip_line_continuations(src: str, i: int) -> int:
    while src.startswith("\\\n", i) or src.startswith("\\\r\n", i):
        i = src.index("\n", i) + 1
    return i


def _read_dollar_quote(src: str, pos: int) -> tuple[str, int] | None:
    """Resolve the '$' at pos when it is '$$' or starts $'...' or $"..."; return its text and the next index.

    For $"..." only the '$' is consumed, leaving the caller on the double quote.
    """
    i = _skip_line_continuations(src, pos + 1)
    nxt = src[i : i + 1]
    if nxt == "'":
        return _read_ansi_c_quote(src, i + 1)
    if nxt == '"':
        return "", i
    if nxt == "$":
        # Bash reads $$'...' as the PID plus a plain single quote, zsh as '$' plus $'...'.
        i += 1
        quote = _skip_line_continuations(src, i)
        if src.startswith("'", quote) and "\\" in src[quote : src.find("'", quote + 1)]:
            block("ambiguous backslash in a quote after '$$'")
        return "$$", i
    return None


def _read_heredoc_body_only(src: str, pos: int, pending: list[tuple[str, bool]]) -> int:
    n = len(src)
    for delim, strip_tabs in pending:
        found = False
        while pos < n:
            nl = src.find("\n", pos)
            if nl == -1:
                raw_line = src[pos:]
                pos = n
            else:
                raw_line = src[pos:nl]
                pos = nl + 1
            cand = raw_line.rstrip("\r")
            if strip_tabs:
                cand = cand.lstrip("\t")
            if cand == delim:
                found = True
                break
        if not found:
            block(f"unterminated heredoc {delim!r}")
    return pos


def _read_heredoc_bodies(
    src: str, pos: int, pending: list[tuple[str, bool, int, bool]]
) -> tuple[int, list[tuple[int, str, bool]]]:
    n = len(src)
    collected: list[tuple[int, str, bool]] = []
    for delim, strip_tabs, op_idx, delim_quoted in pending:
        body_lines: list[str] = []
        found = False
        while pos < n:
            nl = src.find("\n", pos)
            if nl == -1:
                raw_line = src[pos:]
                pos = n
            else:
                raw_line = src[pos:nl]
                pos = nl + 1
            line_no_cr = raw_line.rstrip("\r")
            cand = line_no_cr.lstrip("\t") if strip_tabs else line_no_cr
            if cand == delim:
                found = True
                break
            body_lines.append(line_no_cr)
        if not found:
            block(f"unterminated heredoc {delim!r}")
        collected.append((op_idx, "\n".join(body_lines), delim_quoted))
    return pos, collected


def _read_quoted_word(src: str, pos: int) -> tuple[str, int]:
    """Read a single delimiter word (handling quotes/escapes) inside a balanced scan."""
    n = len(src)
    while pos < n and src[pos] in (" ", "\t"):
        pos += 1
    buf: list[str] = []
    while pos < n and src[pos] not in (" ", "\t", "\r", "\n", ";", "|", "&", ")", "("):
        ch = src[pos]
        if ch == "'":
            pos += 1
            while pos < n and src[pos] != "'":
                buf.append(src[pos])
                pos += 1
            if pos >= n:
                block("unclosed single quote in heredoc delimiter")
            pos += 1
            continue
        if ch == '"':
            pos += 1
            while pos < n and src[pos] != '"':
                if src[pos] == "\\" and pos + 1 < n:
                    pos += 1
                buf.append(src[pos])
                pos += 1
            if pos >= n:
                block("unclosed double quote in heredoc delimiter")
            pos += 1
            continue
        if ch == "\\" and pos + 1 < n:
            buf.append(src[pos + 1])
            pos += 2
            continue
        dollar = _read_dollar_quote(src, pos) if ch == "$" else None
        if dollar is not None:
            text, pos = dollar
            if not text and src.startswith('"', pos):
                block("ambiguous locale-quoted heredoc delimiter")
            buf.append(text)
            continue
        buf.append(ch)
        pos += 1
    return "".join(buf), pos


def _read_balanced_parens(
    src: str, start: int, *, stop_double: bool = False, ansi_c: bool = True
) -> tuple[str, int]:
    """Read starting just after '$(' (or '$((' if stop_double=True) until matching ')' or '))'.

    The ')' of a `case` pattern closes nothing. Taking an argument for the `case` keyword is as unsafe as missing
    the keyword, so only certain command positions count and any other `case WORD in` is blocked.
    """
    i = start
    n = len(src)
    parens: list[tuple[bool, bool]] = []  # (opened inside a word, opened where a command may start) per open "("
    cases: list[tuple[int, str]] = []  # (len(parens), "subject" | "in" | "pattern" | "pattern-word" | "body")
    in_word = False
    word: str | None = ""  # last characters of the current word, None once it has a quote or an expansion
    recent: tuple[str | None, str | None] = ("", "")  # the two words before the current one
    command_pos = not stop_double
    in_test = False
    after_redirect = False
    pending_heredocs: list[tuple[str, bool]] = []

    def case_state() -> str | None:
        return cases[-1][1] if cases and cases[-1][0] == len(parens) else None

    def set_case_state(state: str) -> None:
        cases[-1] = (len(parens), state)

    def command_may_start() -> bool:
        return not in_test and (parens[-1][1] if parens else not stop_double)

    def end_word() -> None:
        nonlocal in_word, word, recent, command_pos, in_test
        if not in_word:
            return
        ended, at_command = word, command_pos
        in_word, word, command_pos = False, "", False
        state = case_state()
        if state == "subject":
            set_case_state("in")
        elif state == "in":
            if ended != "in":
                block("malformed case in command substitution")
            set_case_state("pattern")
        elif state == "pattern" and ended == "esac":
            cases.pop()
            command_pos = True
        elif state in ("pattern", "pattern-word"):
            set_case_state("pattern-word")
        elif at_command and ended == "case":
            cases.append((len(parens), "subject"))
        elif at_command and ended == "[[":
            in_test = True
        elif at_command and ended in COMMAND_FOLLOWS_WORDS:
            if ended == "esac" and state == "body":
                cases.pop()
            command_pos = True
        else:
            if ended == "]]":
                in_test = False
            if ended in ("in", "{") and recent[0] == "case":
                block("ambiguous 'case' in command substitution")
            recent = (recent[1], ended.lstrip("{") if ended else ended)

    while i < n:
        after = _skip_line_continuations(src, i)
        if after != i:
            i = after
            continue
        ch = src[i]
        redirected, after_redirect = after_redirect, False
        if ch in " \t\r":
            end_word()
            i += 1
            continue
        if ch == "\n":
            end_word()
            command_pos = command_may_start()
            i += 1
            if pending_heredocs:
                i = _read_heredoc_body_only(src, i, pending_heredocs)
                pending_heredocs.clear()
            continue
        if not stop_double and ch == "#" and not in_word:
            nl = src.find("\n", i)
            if nl == -1:
                block("unclosed command substitution")
            i = nl
            continue
        if ch in "<>":
            body_start = 0 if stop_double else _process_sub_start(src, i)
            if body_start:
                i = _read_balanced_parens(src, body_start, ansi_c=ansi_c)[1]
                in_word, word = True, None
                continue
            end_word()
            command_pos = False
            if not stop_double and src.startswith("<<<", i):
                i += 3
            elif not stop_double and src.startswith("<<", i):
                strip_tabs = src.startswith("<<-", i)
                delim, i = _read_quoted_word(src, i + (3 if strip_tabs else 2))
                if delim:
                    pending_heredocs.append((delim, strip_tabs))
            else:
                after_redirect = True
                i += 1
            continue
        if ch in ";&|":
            end_word()
            if redirected and ch != ";":  # ">&" and ">|" are redirections
                command_pos = False
                i += 1
                continue
            command_pos = command_may_start()
            recent = ("", "")
            if case_state() == "body" and src.startswith((";;", ";&", ";|"), i):
                set_case_state("pattern")
                i += 3 if src.startswith(";;&", i) else 2
            else:
                i += 1
            continue
        if ch == "(":
            if case_state() == "pattern" and not in_word:
                set_case_state("pattern-word")
                i += 1
                continue
            if not stop_double and not in_word and src.startswith("((", i):
                i = _read_balanced_parens(src, i + 2, stop_double=True, ansi_c=ansi_c)[1]
                command_pos = False
                continue
            empty = EMPTY_PARENS_RE.match(src, i)
            if empty and word is not None and not word.endswith("="):  # function definition
                in_word, word, recent = False, "", ("", "")
                command_pos = command_may_start()
                i = empty.end()
                continue
            command_pos = command_pos and not in_word
            parens.append((in_word, command_pos))
            in_word, word = False, ""
            i += 1
            continue
        if ch == ")":
            end_word()
            state = case_state()
            if state in ("pattern", "pattern-word"):
                set_case_state("body")
                command_pos = command_may_start()
                i += 1
                continue
            if state is not None:
                block("unclosed case in command substitution")
            if parens:
                in_word, command_pos = parens.pop()
                word = None if in_word else ""
                i += 1
                continue
            if not stop_double:
                return src[start:i], i + 1
            if src.startswith(")", i + 1):
                return src[start:i], i + 2
            block("unclosed arithmetic expansion '$(('")
        if ch == "\\" and i + 1 < n:
            i += 2
        elif ch == "'":
            i = src.find("'", i + 1) + 1
            if not i:
                block("unclosed single quote in command substitution")
        elif ch == '"':
            i = _read_double_quotes(src, i + 1, None, ansi_c=ansi_c)[1]
        else:
            special = _read_dollar_quote(src, i) if ansi_c and ch == "$" else None
            if special is None and ch in "$`":
                special = _read_expansion(src, i, None, ansi_c=ansi_c)
            if special is None:
                in_word = True
                word = None if word is None else (word + ch)[-16:]
                i += 1
                continue
            i = special[1]
        in_word, word = True, None
    block("unclosed command/arithmetic substitution")


def _read_backtick(src: str, start: int, *, in_double: bool = False) -> tuple[str, int]:
    """Read until the closing backtick; inside "..." a backslash also escapes a double quote."""
    escapable = '`\\$"' if in_double else "`\\$"
    i = start
    n = len(src)
    buf: list[str] = []
    while i < n:
        ch = src[i]
        if ch == "\\" and i + 1 < n:
            nxt = src[i + 1]
            if nxt in escapable:
                buf.append(nxt)
                i += 2
                continue
            if nxt == "\n":
                i += 2
                continue
        if ch == "`":
            return "".join(buf), i + 1
        buf.append(ch)
        i += 1
    block("unclosed backtick command substitution")


def _process_sub_start(src: str, pos: int) -> int:
    """Index just after the "(" when a <(...) or >(...) starts at pos, else 0."""
    if src[pos] not in "<>":
        return 0
    paren = _skip_line_continuations(src, pos + 1)
    return paren + 1 if src.startswith("(", paren) else 0


def _read_expansion(
    src: str,
    pos: int,
    subs: list[str] | None,
    *,
    in_double: bool = False,
    ansi_c: bool = True,
    backtick_modes: tuple[bool, ...] | None = None,
) -> tuple[str, int] | None:
    """Read a $(...), $((...)), ${...}, `...` or $$ at pos; return its text and the next index.

    The commands it runs are added to subs (None only skips it). backtick_modes lists the `in_double` readings
    to add where shells disagree on them.
    """
    if src[pos] == "`":
        for mode in backtick_modes or (in_double,):
            sub, end = _read_backtick(src, pos + 1, in_double=mode)
            if subs is not None and sub not in subs[-1:]:
                subs.append(sub)
        return f"`{sub}`", end
    after = _skip_line_continuations(src, pos + 1)
    if src.startswith("$", after):
        return "$$", after + 1
    if src.startswith("{", after):
        return _read_param_expansion(src, after + 1, subs, in_double=in_double, ansi_c=ansi_c)
    if not src.startswith("(", after):
        return None
    after2 = _skip_line_continuations(src, after + 1)
    if src.startswith("(", after2):
        expr, end = _read_balanced_parens(src, after2 + 1, stop_double=True, ansi_c=ansi_c)
        if subs is not None:
            subs.extend(_extract_unquoted_substitutions(expr))
        return f"$(({expr}))", end
    sub, end = _read_balanced_parens(src, after + 1, ansi_c=ansi_c)
    if subs is not None:
        subs.append(sub)
    return f"$({sub})", end


def _read_double_quotes(src: str, start: int, subs: list[str] | None, *, ansi_c: bool) -> tuple[str, int]:
    """Read starting just after a double quote until the closing one; return the unquoted text."""
    i = start
    n = len(src)
    buf: list[str] = []
    while i < n:
        ch = src[i]
        if ch == '"':
            return "".join(buf), i + 1
        if ch == "\\" and i + 1 < n:
            nxt = src[i + 1]
            if nxt != "\n":
                buf.append(nxt if nxt in '"\\$`' else ch + nxt)
            i += 2
            continue
        expansion = _read_expansion(src, i, subs, in_double=True, ansi_c=ansi_c) if ch in "$`" else None
        if expansion is not None:
            text, i = expansion
            buf.append(text)
            continue
        buf.append(ch)
        i += 1
    block("unclosed double quote")


def _read_param_expansion(
    src: str, start: int, subs: list[str] | None, *, in_double: bool, ansi_c: bool
) -> tuple[str, int]:
    """Read starting just after '${' until the matching '}'; return the text without its quotes."""
    i = _skip_line_continuations(src, start)
    n = len(src)
    if src.startswith((" ", "\t", "\r", "\n", "|"), i):
        block("command substitution in '${ ...; }' form")
    buf: list[str] = []
    braces = 0
    first_close = -1
    while i < n:
        after = _skip_line_continuations(src, i)
        if after != i:
            i = after
            continue
        ch = src[i]
        if ch == "}" and braces == 0:
            # Bash ends at the first "}", zsh at the balanced one.
            if first_close >= 0 and PARAM_BRACE_AMBIGUOUS_RE.search(src, first_close, i):
                block("ambiguous braces in parameter expansion")
            return "${" + "".join(buf) + "}", i + 1
        if ch == "\\" and i + 1 < n:
            buf.append(src[i + 1])
            i += 2
            continue
        if ch == "'":
            end = src.find("'", i + 1)
            if not in_double:
                if end == -1:
                    block("unclosed single quote in parameter expansion")
                buf.append(src[i + 1 : end])
                i = end + 1
                continue
            # Inside "..." Bash pairs single quotes but zsh and POSIX shells read them literally.
            if end != -1:
                if PARAM_QUOTE_AMBIGUOUS_RE.search(src, i, end):
                    block("ambiguous single quote in a double-quoted parameter expansion")
                buf.append(src[i : end + 1])
                i = end + 1
                continue
        if ch == '"':
            text, i = _read_double_quotes(src, i + 1, subs, ansi_c=ansi_c)
            buf.append(text)
            continue
        special = _read_dollar_quote(src, i) if ansi_c and ch == "$" and not in_double else None
        if special is None and ch in "$`":
            modes = (False, True) if in_double else None
            special = _read_expansion(src, i, subs, in_double=in_double, ansi_c=ansi_c, backtick_modes=modes)
        if special is not None:
            text, i = special
            buf.append(text)
            continue
        body_start = 0 if in_double else _process_sub_start(src, i)
        if body_start:
            sub, i = _read_balanced_parens(src, body_start, ansi_c=ansi_c)
            if subs is not None:
                subs.append(sub)
            buf.append(f"{ch}({sub})")
            continue
        if ch == "{":
            braces += 1
        elif ch == "}":
            braces -= 1
            if first_close < 0:
                first_close = i
        buf.append(ch)
        i += 1
    block("unclosed parameter expansion '${'")


def _extract_unquoted_substitutions(text: str) -> list[str]:
    """Extract $(...) and backtick substitutions from unquoted heredoc/arithmetic text."""
    subs: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        # ${...} is not skipped as a unit: quotes are literal here, so scan its text like the rest.
        if ch == "`" or (ch == "$" and not text.startswith("{", _skip_line_continuations(text, i + 1))):
            expansion = _read_expansion(text, i, subs, backtick_modes=(False, True))
            if expansion is not None:
                i = expansion[1]
                continue
        i += 1
    return subs


def _scan_shell(
    src: str, *, ansi_c: bool = True
) -> tuple[list[Token], list[str], list[tuple[list[Token], str, bool]]]:
    """Quote-aware linear POSIX shell scanner emitting typed tokens, substitutions, and heredocs."""
    tokens: list[Token] = []
    substitutions: list[str] = []
    heredocs: list[tuple[list[Token], str, bool]] = []

    line_tokens: list[Token] = []
    pending_heredocs: list[tuple[str, bool, int, bool]] = []
    expect_heredoc_delim: tuple[bool, int] | None = None

    word_buf: list[str] = []
    in_word = False
    word_quoted = False
    word_proc_subs: list[tuple[str, str]] = []

    def flush_word() -> None:
        nonlocal in_word, word_quoted, expect_heredoc_delim
        if not in_word:
            return
        val = "".join(word_buf)
        was_quoted = word_quoted
        word_buf.clear()
        in_word = False
        word_quoted = False
        tok = Token("WORD", val, quoted=was_quoted, proc_subs=tuple(word_proc_subs))
        word_proc_subs.clear()
        tokens.append(tok)
        line_tokens.append(tok)
        if expect_heredoc_delim is not None:
            strip_tabs, op_idx = expect_heredoc_delim
            expect_heredoc_delim = None
            pending_heredocs.append((val, strip_tabs, op_idx, was_quoted))

    def slice_pipeline(toks: list[Token], op_idx: int) -> list[Token]:
        left = op_idx
        while left > 0 and not (toks[left - 1].kind == "OP" and toks[left - 1].value in PIPELINE_BOUNDARIES):
            left -= 1
        right = op_idx + 1
        while right < len(toks) and not (toks[right].kind == "OP" and toks[right].value in PIPELINE_BOUNDARIES):
            right += 1
        return toks[left:right]

    i = 0
    n = len(src)
    while i < n:
        ch = src[i]

        if ch == "\\" and i + 1 < n and src[i + 1] == "\n":
            i += 2
            continue
        if ch == "\\" and i + 2 < n and src[i + 1] == "\r" and src[i + 2] == "\n":
            i += 3
            continue

        if ch == "\n":
            flush_word()
            if expect_heredoc_delim is not None:
                block("heredoc operator missing delimiter")
            tokens.append(Token("NEWLINE", "\n"))
            i += 1
            if pending_heredocs:
                snapshot = list(line_tokens)
                i, new_docs = _read_heredoc_bodies(src, i, pending_heredocs)
                for op_idx, body, delim_quoted in new_docs:
                    heredocs.append((slice_pipeline(snapshot, op_idx), body, delim_quoted))
                pending_heredocs.clear()
            line_tokens = []
            continue

        if ch in (" ", "\t", "\r"):
            flush_word()
            i += 1
            continue

        if ch == "#" and not in_word:
            nl = src.find("\n", i)
            if nl == -1:
                break
            i = nl
            continue

        dollar = _read_dollar_quote(src, i) if (ansi_c and ch == "$") else None
        if dollar is not None:
            text, i = dollar
            if not text and expect_heredoc_delim is not None and src.startswith('"', i):
                block("ambiguous locale-quoted heredoc delimiter")
            in_word = True
            word_quoted = word_quoted or src[i - 1] == "'"
            word_buf.append(text)
            continue

        if ch == "'":
            in_word = True
            word_quoted = True
            i += 1
            closed = False
            while i < n:
                if src[i] == "'":
                    closed = True
                    i += 1
                    break
                word_buf.append(src[i])
                i += 1
            if not closed:
                block("unclosed single quote")
            continue

        if ch == '"':
            in_word = True
            word_quoted = True
            text, i = _read_double_quotes(src, i + 1, substitutions, ansi_c=ansi_c)
            word_buf.append(text)
            continue

        if ch == "\\" and i + 1 < n:
            in_word = True
            word_quoted = True
            word_buf.append(src[i + 1])
            i += 2
            continue

        # Standalone command-position arithmetic (( ... ))
        if not in_word and src.startswith("((", i):
            expr, i = _read_balanced_parens(src, i + 2, stop_double=True)
            substitutions.extend(_extract_unquoted_substitutions(expr))
            tok = Token("WORD", f"(({expr}))", quoted=False)
            tokens.append(tok)
            line_tokens.append(tok)
            continue

        expansion = _read_expansion(src, i, substitutions, ansi_c=ansi_c) if ch in "$`" else None
        if expansion is not None:
            in_word = True
            text, i = expansion
            word_buf.append(text)
            continue

        body_start = _process_sub_start(src, i)
        if body_start:
            in_word = True
            sub, i = _read_balanced_parens(src, body_start, ansi_c=ansi_c)
            substitutions.append(sub)
            word_proc_subs.append((ch, sub))
            word_buf.append(f"{ch}({sub})")
            continue

        matched_op: str | None = None
        for op in OPERATORS_ORDERED:
            if src.startswith(op, i):
                matched_op = op
                break
        if matched_op is not None:
            if matched_op in REDIRECT_OPS and in_word and not word_quoted and FD_NUM_PREFIX_RE.fullmatch("".join(word_buf)):
                word_buf.clear()
                in_word = False
            else:
                flush_word()
            op_tok = Token("OP", matched_op)
            tokens.append(op_tok)
            op_idx = len(line_tokens)
            line_tokens.append(op_tok)
            if matched_op in ("<<", "<<-"):
                expect_heredoc_delim = (matched_op == "<<-", op_idx)
            i += len(matched_op)
            continue

        in_word = True
        word_buf.append(ch)
        i += 1

    flush_word()
    if expect_heredoc_delim is not None:
        block("heredoc operator missing delimiter")
    if pending_heredocs:
        block("unterminated heredoc at end of command")
    return tokens, substitutions, heredocs


def _split_pipelines(tokens: list[Token]) -> list[list[Token]]:
    pipelines: list[list[Token]] = []
    cur: list[Token] = []
    brace_depth = 0
    for tok in tokens:
        if tok.kind == "WORD" and not tok.quoted:
            if tok.value == "{":
                brace_depth += 1
            elif tok.value == "}" and brace_depth > 0:
                brace_depth -= 1
        if brace_depth == 0 and (tok.kind == "NEWLINE" or (tok.kind == "OP" and tok.value in PIPELINE_BOUNDARIES)):
            if cur:
                pipelines.append(cur)
                cur = []
        else:
            cur.append(tok)
    if cur:
        pipelines.append(cur)
    return pipelines


def _split_segments(tokens: list[Token]) -> list[list[Token]]:
    segments: list[list[Token]] = []
    cur: list[Token] = []
    for tok in tokens:
        is_brace_sep = tok.kind == "WORD" and not tok.quoted and tok.value in ("{", "}")
        if tok.kind == "NEWLINE" or is_brace_sep or (tok.kind == "OP" and tok.value in SEGMENT_OPS):
            if cur:
                segments.append(cur)
                cur = []
        else:
            cur.append(tok)
    if cur:
        segments.append(cur)
    return segments


def _strip_redirections_and_prefixes(seg: list[Token]) -> list[str]:
    no_redirs: list[str] = []
    i = 0
    while i < len(seg):
        tok = seg[i]
        if tok.kind == "OP" and tok.value in REDIRECT_OPS:
            i += 2
            continue
        if tok.kind == "WORD":
            no_redirs.append(tok.value)
        i += 1

    j = 0
    while j < len(no_redirs):
        w = no_redirs[j]
        if w in SHELL_KEYWORDS or ENV_ASSIGN_RE.match(w):
            j += 1
            continue
        break
    return no_redirs[j:]


def _skip_assignments(words: list[str]) -> list[str]:
    i = 0
    while i < len(words) and ENV_ASSIGN_RE.match(words[i]):
        i += 1
    return words[i:]


def _takes_next_word(tok: str, short: tuple[str, ...], long: tuple[str, ...]) -> bool:
    """True for an option whose value is the next word; getopt_long also accepts abbreviated long names."""
    return tok in short or (len(tok) > 2 and tok.startswith("--") and any(name.startswith(tok) for name in long))


def _unwrap_command(cmd: list[str], depth: int) -> tuple[str, list[str]] | None:
    if depth > MAX_RECURSION_DEPTH:
        block("command nesting depth exceeded (fail-closed)")
    cmd = _skip_assignments(cmd)
    if not cmd:
        return None
    head = _basename(cmd[0])
    rest = cmd[1:]

    if head == "command":
        i = 0
        is_lookup = False
        while i < len(rest) and rest[i].startswith("-"):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if any(c in ("v", "V") for c in tok[1:]):
                is_lookup = True
            i += 1
        if is_lookup:
            return None
        return _unwrap_command(rest[i:], depth + 1)

    if head == "builtin":
        return _unwrap_command(rest[1:] if rest[:1] == ["--"] else rest, depth + 1)

    if head == "time":
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if tok in ("-f", "--format", "-o", "--output") and i + 1 < len(rest):
                i += 2
            else:
                i += 1
        return _unwrap_command(rest[i:], depth + 1)

    if head == "exec":
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if tok == "-a" and i + 1 < len(rest):
                i += 2
            else:
                i += 1
        return _unwrap_command(rest[i:], depth + 1)

    if head == "sudo":
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            short = ("-u", "-g", "-p", "-C", "-D", "-h", "-r", "-t", "-R", "-T", "-U")
            if _takes_next_word(tok, short, SUDO_VALUE_LONG_FLAGS) and i + 1 < len(rest):
                i += 2
            elif tok.startswith("-") and not tok.startswith("--") and len(tok) > 2 and tok[1] in "ugpCDhRTU":
                i += 1
            else:
                i += 1
        return _unwrap_command(rest[i:], depth + 1)

    if head in ("nice", "stdbuf", "nohup", "setsid"):
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if head == "nice" and tok in ("-n", "--adjustment") and i + 1 < len(rest):
                i += 2
            elif (
                head == "stdbuf"
                and _takes_next_word(tok, ("-i", "-o", "-e"), ("--input", "--output", "--error"))
                and i + 1 < len(rest)
            ):
                i += 2
            else:
                i += 1
        return _unwrap_command(rest[i:], depth + 1)

    if head == "timeout":
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if tok in ("-k", "--kill-after", "-s", "--signal") and i + 1 < len(rest):
                i += 2
            else:
                i += 1
        if i < len(rest) and TIMEOUT_NUM_RE.match(rest[i]):
            i += 1
        return _unwrap_command(rest[i:], depth + 1)

    if head == "env":
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if tok.startswith("--split-string="):
                return ("__eval_str__", [tok.split("=", 1)[1]])
            if tok in ("-S", "--split-string"):
                if i + 1 >= len(rest):
                    block("env -S missing command string")
                return ("__eval_str__", [rest[i + 1]])
            if tok.startswith("-S") and len(tok) > 2:
                return ("__eval_str__", [tok[2:]])
            if tok.startswith("-") and not tok.startswith("--") and "S" in tok[1:]:
                idx_s = tok.index("S", 1)
                attached = tok[idx_s + 1 :]
                if attached:
                    return ("__eval_str__", [attached])
                if i + 1 >= len(rest):
                    block("env -S missing command string")
                return ("__eval_str__", [rest[i + 1]])
            if tok in ("-u", "--unset", "-C", "--chdir") and i + 1 < len(rest):
                i += 2
                continue
            if tok.startswith("-") or ENV_ASSIGN_RE.match(tok):
                i += 1
                continue
            break
        return _unwrap_command(rest[i:], depth + 1)

    if head == "script":
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok == "--":
                if i + 1 < len(rest):
                    return _unwrap_command(rest[i + 1 :], depth + 1)
                break
            if tok.startswith("--"):
                opt_name = tok.split("=", 1)[0]
                if len(opt_name) >= 4 and "--command".startswith(opt_name):
                    if "=" in tok:
                        return ("__eval_str__", [tok.split("=", 1)[1]])
                    if i + 1 >= len(rest):
                        block("script --command missing command string")
                    return ("__eval_str__", [rest[i + 1]])
                if opt_name in ("--log-in", "--log-out", "--log-io", "--log-timing", "--echo", "--output-limit"):
                    i += 1 if "=" in tok else 2
                    continue
                if opt_name in ("--append", "--flush", "--force", "--quiet", "--return", "--timing", "--help", "--version"):
                    i += 1
                    continue
                block(f"unrecognized script option {tok!r} (fail-closed)")
            if tok.startswith("-") and len(tok) > 1:
                flags = tok[1:]
                j = 0
                step = 1
                while j < len(flags):
                    ch = flags[j]
                    if ch == "c":
                        attached = flags[j + 1 :]
                        if attached:
                            return ("__eval_str__", [attached])
                        if i + 1 >= len(rest):
                            block("script -c missing command string")
                        return ("__eval_str__", [rest[i + 1]])
                    if ch in "IOBTEo":
                        if j + 1 >= len(flags):
                            step = 2
                        break
                    if ch == "t":
                        # Optional attached value only; never consumes the next token.
                        break
                    if ch in "aefqVh":
                        j += 1
                        continue
                    block(f"unrecognized script flag -{ch} (fail-closed)")
                i += step
                continue
            # Positional filename (e.g. /dev/null): util-linux still parses later flags.
            i += 1
        return None

    if head == "xargs":
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if tok.startswith("--"):
                if "=" not in tok and tok in ("--max-args", "--max-procs", "--replace", "--delimiter", "--arg-file"):
                    i += 2
                else:
                    i += 1
                continue
            if tok.startswith("-"):
                if len(tok) == 2 and tok[1] in ("I", "L", "n", "P", "d", "E", "a", "s"):
                    i += 2
                else:
                    i += 1
                continue
            break
        return _unwrap_command(rest[i:], depth + 1)

    return (head, rest)


def _inspect_python_inline(code: str) -> None:
    _check_hosts(code, "python inline code references paid API host")
    if PYTHON_CLASS1_REF_RE.search(code):
        block("python inline code references Class-1 media router")
    if PYTHON_NESTED_CLI_RE.search(code) and PYTHON_AGENT_LIT_RE.search(code):
        _decide("agent_clis", "python inline code starts another agent CLI")


def _inspect_python_module(mod: str, args: list[str]) -> None:
    mod_lower = mod.lower()
    mod_tail = mod_lower.rsplit(".", 1)[-1]
    if mod_lower in ("media_router", "tools.media_router") or mod_tail in ("class1", "media_router"):
        _inspect_script_invocation("class1.py", args)
    elif mod_tail in UPSTREAM_PAID_VERBS:
        _inspect_script_invocation(mod_tail, args)


def _inspect_script_invocation(script_name: str, args: list[str]) -> None:
    if _is_class1_script(script_name):
        if not args:
            block(f"{script_name} invoked without literal 'quote' subcommand")
        first = args[0]
        if first != "quote" or _has_shell_expansion(first):
            block(f"only literal 'quote' is allowed on {script_name} (got {first!r})")
        return

    stem = _stem(script_name)
    if stem in UPSTREAM_PAID_VERBS:
        blocked_verbs = UPSTREAM_PAID_VERBS[stem]
        for arg in args:
            if _has_shell_expansion(arg):
                block(f"shell expansion passed to {script_name}")
            if arg.lower() in blocked_verbs:
                block(f"blocked paid verb {arg!r} on {script_name}")


def _check_pkg_target(target_tok: str) -> None:
    target = target_tok.lower()
    pkg_base = target.split("@")[0] if not target.startswith("@") else "@" + target[1:].split("@")[0]
    _decide_bin(PKG_BINS.get(pkg_base, _basename(pkg_base)), f"package runner starts {target_tok!r}")


def _inspect_simple_command(cmd_words: list[str], depth: int) -> None:
    if depth > MAX_RECURSION_DEPTH:
        block("command nesting depth exceeded (fail-closed)")
    resolved = _unwrap_command(cmd_words, depth)
    if resolved is None:
        return
    head, rest = resolved

    if head == "__eval_str__":
        _check_shell_command(rest[0], depth + 1)
        return

    if not _is_info_call(rest):
        _decide_bin(head, f"command starts {head!r}")

    if head == "eval":
        if rest:
            _check_shell_command(" ".join(rest), depth + 1)
        return

    if head == "find":
        i = 0
        while i < len(rest):
            if rest[i] in ("-exec", "-execdir", "-ok", "-okdir"):
                sub: list[str] = []
                i += 1
                while i < len(rest) and rest[i] not in (";", "+"):
                    sub.append(rest[i])
                    i += 1
                if sub:
                    _inspect_simple_command(sub, depth + 1)
            i += 1
        return

    if head == "uv":
        uv_global_value_flags = {
            "--directory",
            "--project",
            "--config-file",
            "--cache-dir",
            "--python-preference",
            "--default-index",
            "--index",
            "--index-url",
            "--extra-index-url",
            "--find-links",
            "--link-mode",
            "--keyring-provider",
            "--python-fetch",
            "--exclude-newer",
            "--color",
            "--allow-insecure-host",
            "-C",
        }
        pos = 0
        while pos < len(rest) and rest[pos].startswith("-"):
            tok = rest[pos]
            if tok == "--":
                pos += 1
                break
            if tok in uv_global_value_flags and pos + 1 < len(rest):
                pos += 2
            else:
                pos += 1
        if pos >= len(rest):
            return
        subcmd = rest[pos]
        subargs = rest[pos + 1 :]
        if subcmd == "run":
            i = 0
            while i < len(subargs) and subargs[i].startswith("-"):
                tok = subargs[i]
                if tok == "--":
                    i += 1
                    break
                if tok == "-m":
                    if i + 1 < len(subargs):
                        _inspect_python_module(subargs[i + 1], subargs[i + 2 :])
                    return
                if tok.startswith("-m") and len(tok) > 2:
                    _inspect_python_module(tok[2:], subargs[i + 1 :])
                    return
                if tok in ("--project", "--group", "--extra", "--with", "--python", "--directory", "--env-file", "-p") and i + 1 < len(subargs):
                    i += 2
                else:
                    i += 1
            if i < len(subargs):
                if subargs[i].lower().endswith(".py") or _is_class1_path(subargs[i]):
                    _inspect_script_invocation(
                        "class1.py" if _is_class1_path(subargs[i]) else _basename(subargs[i]),
                        subargs[i + 1 :],
                    )
                else:
                    _inspect_simple_command(subargs[i:], depth + 1)
            return
        if subcmd == "tool" and subargs and subargs[0] == "run":
            args = subargs[1:]
            pkg_val_flags = ("-p", "--package", "--python", "--from", "--with")
            skip_val_flags = uv_global_value_flags | {"--python"}
            i = 0
            while i < len(args) and args[i].startswith("-"):
                tok = args[i]
                if tok == "--":
                    i += 1
                    break
                if "=" in tok:
                    opt_name, opt_val = tok.split("=", 1)
                    if opt_name in pkg_val_flags:
                        _check_pkg_target(opt_val)
                    i += 1
                elif tok in pkg_val_flags and i + 1 < len(args):
                    _check_pkg_target(args[i + 1])
                    i += 2
                elif tok in skip_val_flags and i + 1 < len(args):
                    i += 2
                else:
                    i += 1
            if i < len(args):
                _check_pkg_target(args[i])
            return
        return

    pkg_args: list[str] | None = None
    if head in PKG_RUNNERS:
        pkg_args = rest
    elif head in ("npm", "pnpm", "yarn", "bun"):
        node_global_val_flags = {"--prefix", "--userconfig", "--cache", "--loglevel", "--registry", "-C", "--dir", "-w", "--workspace"}
        p = 0
        while p < len(rest) and rest[p].startswith("-"):
            tok = rest[p]
            if tok == "--":
                p += 1
                break
            if "=" not in tok and tok in node_global_val_flags and p + 1 < len(rest):
                p += 2
            else:
                p += 1
        if p < len(rest):
            sub = rest[p]
            if (head in ("npm", "pnpm") and sub in ("exec", "x")) or (head in ("pnpm", "yarn") and sub == "dlx") or (head == "bun" and sub == "x"):
                pkg_args = rest[p + 1 :]

    if pkg_args is not None:
        args = pkg_args
        pkg_val_flags = ("-p", "--package", "--python", "--from", "--with")
        skip_val_flags = {
            "-w",
            "--workspace",
            "--registry",
            "--prefix",
            "--index-url",
            "--extra-index-url",
            "--color",
            "--allow-insecure-host",
            "--cache",
            "--loglevel",
            "--userconfig",
        }
        i = 0
        while i < len(args) and args[i].startswith("-"):
            tok = args[i]
            if tok == "--":
                i += 1
                break
            if tok in ("-c", "--call"):
                if i + 1 < len(args):
                    _check_shell_command(args[i + 1], depth + 1)
                return
            if "=" in tok:
                opt_name, opt_val = tok.split("=", 1)
                if opt_name in pkg_val_flags:
                    _check_pkg_target(opt_val)
                i += 1
            elif tok in pkg_val_flags and i + 1 < len(args):
                _check_pkg_target(args[i + 1])
                i += 2
            elif tok in skip_val_flags and i + 1 < len(args):
                i += 2
            else:
                i += 1
        if i < len(args):
            _check_pkg_target(args[i])
        return

    if head in SHELL_BINS:
        i = 0
        is_pwsh = head in POWERSHELL_BINS
        while i < len(rest):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if is_pwsh:
                if tok.lower() in ("-c", "-command"):
                    if i + 1 < len(rest):
                        _check_shell_command(rest[i + 1], depth + 1)
                    return
                if tok.lower() in ("-executionpolicy", "-ep", "-windowstyle", "-inputformat", "-outputformat") and i + 1 < len(rest):
                    i += 2
                    continue
                if tok.startswith("-"):
                    i += 1
                    continue
                break
            if tok in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file") and i + 1 < len(rest):
                i += 2
                continue
            if tok.lower() == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]):
                if i + 1 < len(rest):
                    _check_shell_input(rest[i + 1], depth + 1, posix_sh=head in POSIX_SH_BINS)
                return
            if tok.startswith("-") or tok.startswith("+"):
                i += 1
                continue
            break
        return

    if PYTHON_BIN_RE.match(head):
        i = 0
        while i < len(rest):
            tok = rest[i]
            if tok == "--":
                i += 1
                break
            if tok == "-c":
                if i + 1 < len(rest):
                    _inspect_python_inline(rest[i + 1])
                return
            if tok.startswith("-c") and len(tok) > 2:
                _inspect_python_inline(tok[2:])
                return
            if tok == "-m":
                if i + 1 < len(rest):
                    _inspect_python_module(rest[i + 1], rest[i + 2 :])
                return
            if tok.startswith("-m") and len(tok) > 2:
                _inspect_python_module(tok[2:], rest[i + 1 :])
                return
            if tok in ("-W", "-X", "--check-hash-based-pycs") and i + 1 < len(rest):
                i += 2
                continue
            if (tok.startswith("-W") or tok.startswith("-X")) and len(tok) > 2:
                i += 1
                continue
            if tok.startswith("-") and not tok.startswith("--"):
                flags = tok[1:]
                if "c" in flags:
                    after = flags[flags.index("c") + 1 :]
                    code = after if after else (rest[i + 1] if i + 1 < len(rest) else "")
                    _inspect_python_inline(code)
                    return
                if "m" in flags:
                    after = flags[flags.index("m") + 1 :]
                    if after:
                        _inspect_python_module(after, rest[i + 1 :])
                    elif i + 1 < len(rest):
                        _inspect_python_module(rest[i + 1], rest[i + 2 :])
                    return
                i += 1
                continue
            if tok.startswith("--"):
                i += 1
                continue
            _inspect_script_invocation("class1.py" if _is_class1_path(tok) else _basename(tok), rest[i + 1 :])
            return
        return

    _inspect_script_invocation(head, rest)


def _is_stdin_path(tok: str) -> bool:
    """True for a script path that names an inherited descriptor or a <(...) process substitution."""
    return tok.startswith("<(") or STDIN_PATH_RE.fullmatch(tok) is not None


def _sources_stdin(head: str, rest: list[str]) -> bool:
    if head not in SOURCE_BINS:
        return False
    args = rest[1:] if rest[:1] == ["--"] else rest
    return bool(args) and _is_stdin_path(args[0])


def _segments_with_proc_subs(tokens: list[Token], depth: int) -> list[list[Token]]:
    """Split tokens into segments, adding those of its process substitutions (they share its stdin or output)."""
    if depth > MAX_RECURSION_DEPTH:
        block("command nesting depth exceeded (fail-closed)")
    segments = _split_segments(tokens)
    for tok in tokens:
        for _, body in tok.proc_subs:
            segments.extend(_segments_with_proc_subs(_scan_shell(body)[0], depth + 1))
    return segments


def _pipeline_heads(pipeline_tokens: list[Token], depth: int) -> list[str]:
    heads: list[str] = []
    for seg in _segments_with_proc_subs(pipeline_tokens, depth):
        cmd_words = _strip_redirections_and_prefixes(seg)
        if not cmd_words:
            continue
        resolved = _unwrap_command(cmd_words, depth)
        if resolved is not None:
            heads.append("bash" if _sources_stdin(*resolved) else resolved[0])
    return heads


PIPE_TEXT_EMITTERS = frozenset({"echo", "printf"})


def _shell_reads_stdin(head: str, rest: list[str]) -> bool:
    is_pwsh = head in POWERSHELL_BINS
    reads_stdin_flag = False
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == "--":
            return reads_stdin_flag or i + 1 >= len(rest) or _is_stdin_path(rest[i + 1])
        if is_pwsh:
            if tok.lower() in ("-c", "-command", "-f", "-file"):
                return False
            if tok.lower() in ("-executionpolicy", "-ep", "-windowstyle", "-inputformat", "-outputformat") and i + 1 < len(rest):
                i += 2
                continue
            if tok.startswith("-"):
                i += 1
                continue
            return False
        if tok in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file") and i + 1 < len(rest):
            i += 2
            continue
        if tok == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]):
            return False
        if tok == "-s" or (tok.startswith("-") and not tok.startswith("--") and "s" in tok[1:]):
            reads_stdin_flag = True
            i += 1
            continue
        if tok.startswith("-") or tok.startswith("+"):
            i += 1
            continue
        return reads_stdin_flag or _is_stdin_path(tok)
    return True


def _python_reads_stdin(rest: list[str]) -> bool:
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == "--":
            return i + 1 >= len(rest) or _is_stdin_path(rest[i + 1])
        if tok == "-":
            return True
        if tok in ("-c", "-m"):
            return False
        if tok in ("-W", "-X", "--check-hash-based-pycs") and i + 1 < len(rest):
            i += 2
            continue
        if (tok.startswith("-c") or tok.startswith("-m")) and len(tok) > 2:
            return False
        if (tok.startswith("-W") or tok.startswith("-X")) and len(tok) > 2:
            i += 1
            continue
        if tok.startswith("-") and not tok.startswith("--"):
            if "c" in tok[1:] or "m" in tok[1:]:
                return False
            i += 1
            continue
        if tok.startswith("--"):
            i += 1
            continue
        return _is_stdin_path(tok)
    return True


def _reads_stdin_kind(cmd_words: list[str], depth: int) -> str | None:
    stripped = _skip_assignments(cmd_words)
    if not stripped:
        return None
    resolved = _unwrap_command(cmd_words, depth)
    if resolved is None:
        if _basename(stripped[0]) == "script":
            return "shell"
        return None
    head, rest = resolved
    if _sources_stdin(head, rest) or (head in SHELL_BINS and _shell_reads_stdin(head, rest)):
        return "shell"
    if PYTHON_BIN_RE.match(head) and _python_reads_stdin(rest):
        return "python"
    return None


def _emitted_args(segments: list[list[Token]], depth: int) -> list[str]:
    """Arguments of the echo/printf commands among segments."""
    args: list[str] = []
    for seg in segments:
        words = _strip_redirections_and_prefixes(seg)
        if len(words) > 1:
            resolved = _unwrap_command(words, depth)
            if resolved is not None and resolved[0] in PIPE_TEXT_EMITTERS:
                args.extend(resolved[1])
    return args


def _inspect_emitted_text(arg_groups: list[list[str]], receivers: list[list[Token]], depth: int) -> None:
    """Inspect echoed/printf'd args as code when a receiver segment is a shell or Python reading them."""
    kinds: set[tuple[str, bool]] = set()
    for seg in receivers:
        words = _strip_redirections_and_prefixes(seg)
        kind = _reads_stdin_kind(words, depth) if words else None
        if kind is not None:
            resolved = _unwrap_command(words, depth)
            kinds.add((kind, resolved is not None and resolved[0] in POSIX_SH_BINS))
    for args in arg_groups:
        for text in (" ".join(args), *(args if len(args) > 1 else ())):
            for kind, posix_sh in kinds:
                if kind == "shell":
                    _check_shell_input(text, depth + 1, posix_sh=posix_sh)
                else:
                    _inspect_python_inline(text)


def _check_shell_input(script: str, depth: int, *, posix_sh: bool) -> None:
    """Inspect a script run by another shell; sh/dash may not support $'...', so read it both ways."""
    _check_shell_command(script, depth)
    if posix_sh and ANSI_C_START_RE.search(script):
        _check_shell_command(script, depth, ansi_c=False)


def _is_text_only(command: str, depth: int, *, ansi_c: bool) -> bool:
    """True when every command in it, substitutions included, only reads or prints text."""
    if depth > MAX_RECURSION_DEPTH:
        return False
    tokens, substitutions, heredocs = _scan_shell(command, ansi_c=ansi_c)
    if any("/dev/tcp" in tok.value or "/dev/udp" in tok.value for tok in tokens):
        return False
    for seg in _split_segments(tokens):
        words = _strip_redirections_and_prefixes(seg)
        resolved = _unwrap_command(words, depth) if words else None
        if resolved is None:
            if words:
                return False
            continue
        head, rest = resolved
        if head not in TEXT_ONLY_BINS and not (head == "git" and rest and rest[0] in TEXT_ONLY_GIT):
            return False
        if any(RUNS_PROGRAM_RE.match(arg) for arg in rest):
            return False
    nested = [*substitutions, *(body for tok in tokens for _, body in tok.proc_subs)]
    for _, body, delim_quoted in heredocs:
        if not delim_quoted:
            nested.extend(_extract_unquoted_substitutions(body))
    return all(_is_text_only(sub, depth + 1, ansi_c=ansi_c) for sub in nested)


def _check_shell_command(command: str, depth: int = 0, *, ansi_c: bool = True) -> None:
    if depth > MAX_RECURSION_DEPTH:
        block("command nesting depth exceeded (fail-closed)")

    tokens, substitutions, heredocs = _scan_shell(command, ansi_c=ansi_c)
    hosts = _find_paid_hosts(command)
    for tok in tokens:
        if tok.kind == "WORD":
            hosts.extend(_find_paid_hosts(tok.value))
    names_config = any(CONFIG_NAME in tok.value for tok in tokens)
    if (hosts or names_config) and not _is_text_only(command, depth, ansi_c=ansi_c):
        for host in dict.fromkeys(hosts):
            _decide_host(host, "command contacts paid API host")
        if names_config:
            ASKS.append(f"command may change {CONFIG_NAME}, which holds the spending rules")
    elif names_config and any(
        op.kind == "OP" and op.value in WRITE_OPS and not (target and HARMLESS_TARGET_RE.fullmatch(target.value))
        for op, target in zip_longest(tokens, tokens[1:])
    ):
        ASKS.append(f"command may change {CONFIG_NAME}, which holds the spending rules")
    for seg in _split_segments(tokens):
        cmd_words = _strip_redirections_and_prefixes(seg)
        if cmd_words:
            _inspect_simple_command(cmd_words, depth)

    # Inspect here-strings (<<<) and echoed/printf'd text piped or process-substituted into shells or Python.
    for pipe in _split_pipelines(tokens):
        for idx, tok in enumerate(pipe):
            if tok.kind == "OP" and tok.value == "<<<" and idx + 1 < len(pipe) and pipe[idx + 1].kind == "WORD":
                hs_val = pipe[idx + 1].value
                heads = _pipeline_heads(pipe, depth)
                if any(h in SHELL_BINS for h in heads):
                    _check_shell_input(hs_val, depth + 1, posix_sh=any(h in POSIX_SH_BINS for h in heads))
                elif any(PYTHON_BIN_RE.match(h) for h in heads):
                    _inspect_python_inline(hs_val)
        stages: list[list[Token]] = []
        cur_stage: list[Token] = []
        for tok in pipe:
            if tok.kind == "OP" and tok.value in ("|", "|&"):
                if cur_stage:
                    stages.append(cur_stage)
                    cur_stage = []
            else:
                cur_stage.append(tok)
        if cur_stage:
            stages.append(cur_stage)
        if len(stages) >= 2:
            earlier_args = _emitted_args([seg for st in stages[:-1] for seg in _segments_with_proc_subs(st, depth)], depth)
            if earlier_args:
                receivers = [seg for st in stages[1:] for seg in _segments_with_proc_subs(st, depth)]
                _inspect_emitted_text([earlier_args], receivers, depth)
        arg_groups = [
            _emitted_args(_segments_with_proc_subs(_scan_shell(body)[0], depth), depth)
            for tok in pipe
            for op, body in tok.proc_subs
            if op == "<"
        ]
        arg_groups = [args for args in arg_groups if args]
        if arg_groups:
            _inspect_emitted_text(arg_groups, _segments_with_proc_subs(pipe, depth), depth)

    for sub in substitutions:
        _check_shell_command(sub, depth + 1, ansi_c=ansi_c)

    for owner_tokens, body, delim_quoted in heredocs:
        if not delim_quoted:
            for sub in _extract_unquoted_substitutions(body):
                _check_shell_command(sub, depth + 1, ansi_c=ansi_c)
        heads = _pipeline_heads(owner_tokens, depth)
        if any(h in SHELL_BINS for h in heads):
            _check_shell_input(body, depth + 1, posix_sh=any(h in POSIX_SH_BINS for h in heads))
        elif any(PYTHON_BIN_RE.match(h) for h in heads):
            _inspect_python_inline(body)


def _check_mcp(tool_name: str, tool_input: dict[str, Any]) -> None:
    serialized = json.dumps(tool_input, ensure_ascii=False)
    for host in dict.fromkeys([*_find_paid_hosts("\n".join(_json_strings(tool_input))), *_find_paid_hosts(serialized)]):
        _decide_host(host, f"MCP tool {tool_name!r} input references paid API host")

    name = tool_name.lower()
    matches = [k for k in OVERRIDES if k.startswith("mcp__") and (name == k or name.startswith(k.rstrip("_") + "__"))]
    override = OVERRIDES[max(matches, key=len)] if matches else None
    segments = {seg for seg in re.split(r"[_-]+", name) if seg}
    for category, known in (
        ("paid_apis", PAID_MCP_SEGMENTS),
        ("domains_hosting", DOMAIN_HOSTING_MCP_SEGMENTS),
        ("agent_clis", AGENT_MCP_SEGMENTS),
    ):
        if segments & known:
            _decide(category, f"MCP tool {tool_name!r} matches {sorted(segments & known)[0]!r}", override)
            return
    _decide("other_mcp", f"MCP tool {tool_name!r} is not a known free tool", override)


def _check_skill(tool_input: dict[str, Any]) -> None:
    skill = tool_input.get("skill")
    if not isinstance(skill, str) or not skill.strip():
        block("Skill tool call missing non-empty 'skill' name")
    bare = skill.strip().rsplit(":", 1)[-1].lower()
    if bare in BLOCKED_SKILLS or skill.strip().lower() in BLOCKED_SKILLS:
        _decide("paid_apis", f"skill {skill!r} uses paid services")


def _show() -> int:
    print(json.dumps({**POLICY, "overrides": OVERRIDES}, indent=2))
    if POLICY_PROBLEM:
        sys.stderr.write(f"[class1_guard] {POLICY_PROBLEM}; every category blocks until it is fixed\n")
        return 1
    return 0


def main() -> None:
    raw = sys.stdin.read()
    if not raw or not raw.strip():
        block("empty hook payload")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        block(f"invalid JSON payload: {exc}")
    if not isinstance(payload, dict):
        block("hook payload must be a JSON object")

    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_name, str) or not tool_name:
        block("missing or invalid 'tool_name'")
    if not isinstance(tool_input, dict):
        block("missing or invalid 'tool_input'")

    if tool_name in ("Bash", "PowerShell"):
        command = tool_input.get("command")
        if not isinstance(command, str):
            block(f"{tool_name} call missing string 'command'")
        _check_shell_command(command)
        return
    if tool_name.startswith("mcp__"):
        _check_mcp(tool_name, tool_input)
        return
    if tool_name == "Skill":
        _check_skill(tool_input)
        return

    block(f"unexpected tool_name {tool_name!r} (fail-closed)")


def _finish() -> None:
    if ASKS:
        reason = "[class1_guard] Needs your approval: " + "; ".join(dict.fromkeys(ASKS))
        decision = {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}
        print(json.dumps({"hookSpecificOutput": decision}))


if __name__ == "__main__":
    if sys.argv[1:] == ["--show"]:
        sys.exit(_show())
    try:
        main()
        _finish()
    except SystemExit:
        raise
    except BaseException as exc:  # pragma: no cover - defensive fail-closed net
        sys.stderr.write(f"[class1_guard] BLOCKED: unexpected error: {exc}\n")
        sys.exit(2)
