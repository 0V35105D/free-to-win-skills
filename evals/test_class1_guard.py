#!/usr/bin/env python3
"""Tests for packs/meta/hooks/class1_guard.py (stdlib-only, fail-closed PreToolUse guard)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD_SCRIPT = REPO_ROOT / "packs" / "meta" / "hooks" / "class1_guard.py"
CONFIG_NAME = "guard_config.json"
# The parser tests need every finding to block, so they run a copy of the guard with a strict config.
STRICT = {"agent_clis": "block", "other_mcp": "block"}
STRICT_TMP = tempfile.TemporaryDirectory()
AGENT = "claude -p hi"
SUBMIT = "python3 tools/media_router/class1.py submit abc123"


def make_guard(folder: Path, config: object = None) -> Path:
    """Copy the guard into folder, with a config next to it unless config is None."""
    script = folder / "class1_guard.py"
    shutil.copy2(GUARD_SCRIPT, script)
    if config is not None:
        text = config if isinstance(config, str) else json.dumps(config)
        (folder / CONFIG_NAME).write_text(text, encoding="utf-8")
    return script


STRICT_GUARD = make_guard(Path(STRICT_TMP.name), STRICT)


def run_guard(raw_input: str, *, script: Path = STRICT_GUARD) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(script)],
        input=raw_input,
        text=True,
        capture_output=True,
        timeout=5,
        check=False,
    )


def bash_payload(command: str, tool_name: str = "Bash") -> str:
    return json.dumps({"tool_name": tool_name, "tool_input": {"command": command}})


class TestClass1Guard(unittest.TestCase):
    def assert_blocked(self, raw_input: str, *, script: Path = STRICT_GUARD, msg: str = "") -> None:
        proc = run_guard(raw_input, script=script)
        self.assertEqual(
            proc.returncode,
            2,
            f"Expected exit 2 (BLOCK) for {msg or raw_input!r}, got {proc.returncode}; "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}",
        )
        self.assertIn("[class1_guard] BLOCKED:", proc.stderr)

    def assert_allowed(self, raw_input: str, *, script: Path = STRICT_GUARD, msg: str = "") -> None:
        proc = run_guard(raw_input, script=script)
        self.assertEqual(
            proc.returncode,
            0,
            f"Expected exit 0 (ALLOW) for {msg or raw_input!r}, got {proc.returncode}; "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}",
        )
        self.assertEqual(proc.stdout, "", f"Expected no prompt for {msg or raw_input!r}")

    def test_malformed_and_unexpected_inputs_fail_closed(self) -> None:
        cases = [
            ("empty stdin", ""),
            ("corrupt json", "{not json"),
            ("non-dict json", "[]"),
            ("missing tool_name", json.dumps({"tool_input": {"command": "ls"}})),
            ("non-dict tool_input", json.dumps({"tool_name": "Bash", "tool_input": "ls"})),
            ("unexpected tool_name", json.dumps({"tool_name": "WebFetch", "tool_input": {}})),
            ("bash missing command", json.dumps({"tool_name": "Bash", "tool_input": {}})),
            ("bash non-string command", json.dumps({"tool_name": "Bash", "tool_input": {"command": 123}})),
            ("skill missing name", json.dumps({"tool_name": "Skill", "tool_input": {}})),
            ("unclosed shell quote", bash_payload("echo 'unterminated")),
        ]
        for label, payload in cases:
            with self.subTest(label):
                self.assert_blocked(payload, msg=label)

    def test_blocks_paid_submit_and_bypass_forms(self) -> None:
        openai_host = "api." + "openai.com"
        meshy_host = "api." + "meshy.ai"
        fal_host = "fal." + "run"
        openrouter = "openrouter." + "ai"
        openai_tail = "openai" + ".com/v1"
        blocked_commands = [
            ("printf octal slashes", f"printf 'https:\\057\\057{openai_host}/v1' | xargs curl"),
            ("ansi-c octal slashes", f"curl $'https:\\057\\057{openai_host}/v1'"),
            ("percent-encoded dot", f"curl https://api%2E{openai_tail}"),
            ("ansi-c hex dot", f"curl $'https://api\\x2e{openai_tail}'"),
            ("ansi-c octal dot", f"curl $'https://api\\56{openai_tail}'"),
            ("ansi-c short unicode dot", f"curl $'https://api\\u2e{openai_tail}'"),
            ("ansi-c long unicode dot", f"curl $'https://api\\U0000002e{openai_tail}'"),
            ("printf %b octal dot", f"printf %b 'https://api\\0056{openai_tail}' | xargs curl"),
            ("unquoted backslash dot", f"curl https://api\\.{openai_tail}"),
            ("nested shell hex dot", f'bash -c "curl \\$\'https://api\\\\x2e{openai_tail}\'"'),
            ("newline escape before host", f"printf 'foo\\n{openai_host}' | xargs curl"),
            ("percent-encoded host", f"curl https:%2F%2F{openai_host}/v1"),
            ("hex-escaped host", f"printf 'https:\\x2f\\x2f{openai_host}' | xargs curl"),
            ("unicode-escaped host", f"printf 'https:\\u002f\\u002f{openai_host}' | xargs curl"),
            ("backslash before host", f"curl https://\\{openai_host}/v1"),
            ("direct class1 submit", "python3 tools/media_router/class1.py submit abc123"),
            ("cmd subst then claude", 'OUT=$(ls); claude -p hi'),
            ("paren then && claude", '(ls)&&claude -p hi'),
            ("cmd subst then class1 submit", 'OUT=$(ls); python3 tools/media_router/class1.py submit abc'),
            ("comment keeps newline claude", "ls # note\nclaude -p hi"),
            ("comment keeps newline route_media", "echo hi # c\npython3 route_media.py image --prompt x"),
            ("hash inside word && claude", "curl http://localhost/#x && claude -p hi"),
            ("hash inside word && submit", "echo a#b && python3 class1.py submit x"),
            ("multiline bash -c", "bash -c 'set -e\nclaude -p hi'"),
            ("multiline eval", "eval 'ls\nclaude -p hi'"),
            ("multiline python -c", "python3 -c \"\nimport subprocess\nsubprocess.run(['claude','-p','hi'])\""),
            ("backslash newline generate_media", "python3 generate_media.py \\\n  batch jobs.json"),
            ("backslash newline cli_media", "python3 cli_media.py --out x \\\n  --execute"),
            ("quoted subst claude", 'X="$(claude -p hi)"'),
            ("backtick subst claude", "X=`claude -p hi`"),
            ("git commit subst claude", 'git commit -m "$(claude -p msg)"'),
            ("uv run generate_media", "uv run generate_media.py batch j"),
            ("uv run python submit", "uv run python tools/media_router/class1.py submit x"),
            ("npm exec claude", "npm exec claude"),
            ("pnpm exec claude", "pnpm exec claude"),
            ("yarn dlx codex", "yarn dlx @openai/codex"),
            ("bun x codex", "bun x codex"),
            ("npx -c claude", "npx -c 'claude -p hi'"),
            ("env attached -S", "env -S'claude -p hi'"),
            ("env clustered -iS", "env -iS 'claude -p hi'"),
            ("exec -a wrapper", "exec -a x claude"),
            ("time -p wrapper", "time -p claude"),
            ("sudo -D wrapper", "sudo -D / claude"),
            ("bash --rcfile -c", "bash --rcfile x -c 'claude -p hi'"),
            ("python -m attached", "python3 -mtools.media_router.class1 submit x"),
            ("python clustered -Bc", 'python3 -Bc "import os; os.system(\'claude -p hi\')"'),
            ("fd redirect 2>/dev/null", "2>/dev/null claude -p hi"),
            ("sudo bash heredoc", "sudo bash <<EOF\nclaude -p hi\nEOF"),
            ("env bash heredoc", "env bash <<EOF\nclaude -p hi\nEOF"),
            ("find -exec claude", "find . -exec claude -p hi \\;"),
            ("python shell=True agent", "python3 -c \"import subprocess; subprocess.run('claude -p hi', shell=True)\""),
            ("python heredoc quote comment bypass", "python3 - <<EOF\nfrom class1 import submit # quote\nsubmit()\nEOF"),
            ("quoted fake heredoc then claude", "echo '<<EOF'\nclaude -p hi\nEOF"),
            ("brace param expansion # then claude", "echo ${#arr[@]} && claude -p hi"),
            ("brace # comment trick then claude", "echo ${x}#y && claude -p hi"),
            ("find {} then second -exec claude", "find . -exec echo {} \\; -exec claude -p hi \\;"),
            ("brace # then submit", "n=${#s}; python3 class1.py submit x"),
            ("cli_media {} --execute", "python3 cli_media.py --in {} --execute"),
            ("heredoc piped to bash", "cat <<EOF | bash\nclaude -p hi\nEOF"),
            ("unquoted heredoc substitution", "cat <<EOF\n$(claude -p hi)\nEOF"),
            ("arithmetic command substitution", "echo $(( $(claude -p 1) + 1 ))"),
            ("here-string into bash", "bash <<< 'claude -p hi'"),
            ("time FOO=1 claude", "time FOO=1 claude"),
            ("sudo FOO=1 claude", "sudo FOO=1 claude"),
            ("uv run -m submit", "uv run -m tools.media_router.class1 submit x"),
            ("uv run --extra claude", "uv run --extra dev claude"),
            ("python -Ximporttime submit", "python3 -Ximporttime tools/media_router/class1.py submit x"),
            ("python -Wignore submit", "python3 -Wignore::DeprecationWarning tools/media_router/class1.py submit x"),
            ("pwsh ExecutionPolicy -Command", "pwsh -ExecutionPolicy Bypass -Command 'claude -p hi'"),
            ("quote-split submit", "python3 tools/media_router/class1.py sub''mit abc123"),
            ("variable submit", "V=submit; python3 tools/media_router/class1.py $V abc123"),
            ("glob class?.py submit", "python3 tools/media_router/class?.py submit abc123"),
            ("media_router module submit", "python3 -m tools.media_router.class1 submit abc123"),
            ("bash -c wrapper", "bash -c 'python3 tools/media_router/class1.py submit abc123'"),
            ("bash -x -c wrapper", "bash -x -c 'python3 tools/media_router/class1.py submit abc123'"),
            ("bash -o pipefail -c wrapper", "bash -o pipefail -c 'claude -p hi'"),
            ("fish -c wrapper", "fish -c 'claude -p hi'"),
            ("heredoc meshy host", f"bash <<EOF\ncurl https://{meshy_host}/v2/text-to-3d\nEOF"),
            ("heredoc nested claude", "bash <<EOF\nclaude -p hi\nEOF"),
            ("env -S wrapper", 'env -S "python3 tools/media_router/class1.py submit abc123"'),
            ("env --split-string wrapper", "env --split-string='claude -p hi'"),
            ("env assignment prefix", "env FOO=1 claude -p hi"),
            ("bare assignment prefix", "FOO=1 claude -p hi"),
            ("abs path claude", "/usr/bin/claude -p hi"),
            ("bash -c abs path claude", "bash -c '/usr/bin/claude -p hi'"),
            ("shell keyword if/then", "if true; then claude -p hi; fi"),
            ("shell braces", "{ claude -p hi; }"),
            ("shell negation", "! claude -p hi"),
            ("leading redirect", "</dev/null claude -p hi"),
            ("timeout -k wrapper", "timeout -k 5 60 claude -p hi"),
            ("timeout float wrapper", "timeout 1.5 claude -p hi"),
            ("nice wrapper", "nice -n 5 claude -p hi"),
            ("setsid wrapper", "setsid claude -p hi"),
            ("stdbuf wrapper", "stdbuf -oL claude -p hi"),
            ("xargs --max-args=1", "echo hi | xargs --max-args=1 claude"),
            ("xargs submit", "echo abc123 | xargs -I{} python3 tools/media_router/class1.py submit {}"),
            ("npx codex", "npx codex exec 'hi'"),
            ("npx claude-code", "npx @anthropic-ai/claude-code -p hi"),
            ("bunx codex", "bunx codex"),
            ("eval wrapper", f'eval "curl https://{openai_host}/v1/images/generations"'),
            ("quote-split paid host", "curl https://api.open''ai.com/v1/images"),
            ("openrouter host", f"curl https://{openrouter}/api/v1/chat"),
            ("python -c paid host", f"python3 -c \"import urllib.request; urllib.request.urlopen('https://{fal_host}/x')\""),
            ("python subprocess nested claude", "python3 -c \"import subprocess; subprocess.run(['claude', '-p', 'hi'])\""),
            ("powershell submit", "python3 tools/media_router/class1.py submit abc123"),
            ("cli_media execute", "python3 cli_media.py --execute"),
            ("generate_media execute", "python3 generate_media.py --execute"),
            ("generate_media batch", "python3 generate_media.py batch jobs.json"),
            ("generate_media resume", "python3 generate_media.py resume job1"),
            ("route_media image", "python3 route_media.py image --prompt hero"),
            ("route_media video", "python3 route_media.py video --prompt walk"),
            ("master_still generate", "python3 master_still.py generate --prompt knight"),
            ("master_still edit", "python3 master_still.py edit --in a.png"),
            ("sprite_set run", "python3 sprite_set.py run spec.json"),
            ("forge_doctor verify-route", "python3 forge_doctor.py --verify-route openai"),
            ("script submit", "script -qec 'python3 tools/media_router/class1.py submit q1' /dev/null"),
            ("script split submit", "script -qec \"python3 tools/media_router/class1.py sub''mit q1\" /dev/null"),
            ("script codex", "script -qec 'codex exec hi' /dev/null"),
            ("uv tool run claude", "uv tool run claude"),
            ("npm x claude", "npm x claude"),
            ("uv --directory run submit", "uv --directory . run python3 tools/media_router/class1.py submit q1"),
            ("echo piped to bash", "echo 'claude -p hi' | bash"),
            ("glob class1 script", "python3 tools/media_router/c*1.py submit q1"),
            ("script devnull then -c", "script -q /dev/null -c 'codex exec hi'"),
            ("script devnull then --", "script -q /dev/null -- codex exec hi"),
            ("script -t before -c", "script -t -c 'codex exec hi' /dev/null"),
            ("script -o size before -c", "script -o 1M -c 'codex exec hi' /dev/null"),
            ("script -qO attached", "script -qO /dev/null -c 'codex exec hi'"),
            ("script --comm abbrev", "script --comm 'codex exec hi' /dev/null"),
            ("echo piped to script", "echo 'codex exec hi' | script -q /dev/null"),
            ("script unset CLAUDECODE submit", "script -q /dev/null -c \"env -u CLAUDECODE python3 tools/media_router/class1.py sub''mit q1\""),
            ("uv --color run submit", "uv --color never run python3 tools/media_router/class1.py submit q1"),
            ("uv --allow-insecure-host run submit", "uv --allow-insecure-host x run python3 tools/media_router/class1.py submit q1"),
            ("uv tool run --from=", "uv tool run --from=@openai/codex foo"),
            ("uvx --from=", "uvx --from=@openai/codex foo"),
            ("npm x --package=", "npm x --package=@anthropic-ai/claude-code foo"),
            ("uv tool run --index-url", "uv tool run --index-url https://example.com claude"),
            ("npm --yes x claude", "npm --yes x claude"),
            ("npm x -w a claude", "npm x -w a claude"),
            ("echo piped to brace bash", "echo 'claude -p hi' | { bash; }"),
            ("brace echo piped to bash", "{ echo 'claude -p hi'; } | bash"),
            ("glob ext star", "python3 tools/media_router/c*1.p* submit q1"),
            ("glob ext bracket", "python3 tools/media_router/c*1.[p]y submit q1"),
            ("glob all in media_router", "python3 tools/media_router/*.py submit q1"),
        ]
        for label, cmd in blocked_commands:
            tool = "PowerShell" if label == "powershell submit" else "Bash"
            with self.subTest(label):
                self.assert_blocked(bash_payload(cmd, tool_name=tool), msg=label)

    def test_blocks_dollar_quoting_bypasses(self) -> None:
        submit = "python3 tools/media_router/class1.py submit q1"
        blocked_commands = [
            ("ansi-c escaped quote desync", "echo $'\\'' ; claude -p hi # '"),
            ("ansi-c escaped quote desync submit", f"echo $'\\'' ; {submit} # '"),
            ("ansi-c escaped backslash closes", "echo $'a\\\\' ; claude -p hi # '"),
            ("ansi-c desync in substitution", "x=$(echo $'\\'' ) ; claude -p hi # ')"),
            ("ansi-c desync inside substitution", "x=$(echo $'\\'' ; claude -p hi # '\n)"),
            ("ansi-c desync in quoted substitution", "x=\"$(echo $'\\'' )\" ; claude -p hi # ')\""),
            ("ansi-c desync in backticks", "x=`echo $'\\\\'' ; claude -p hi # '`"),
            ("ansi-c desync over line continuation", "echo $\\\n'\\'' ; claude -p hi # '"),
            ("ansi-c split agent", "$'cla'$'ude' -p hi"),
            ("ansi-c hex agent", "$'\\x63laude' -p hi"),
            ("ansi-c braced hex agent", "$'\\x{63}laude' -p hi"),
            ("ansi-c octal agent", "$'\\143laude' -p hi"),
            ("ansi-c overflowing octal agent", "$'\\543laude' -p hi"),
            ("ansi-c unicode agent", "$'\\u63laude' -p hi"),
            ("ansi-c long unicode agent", "$'\\U00000063laude' -p hi"),
            ("ansi-c unknown escape agent", "$'c\\laude' -p hi"),
            ("ansi-c nul-terminated agent", "$'cla\\0'ude -p hi"),
            ("ansi-c text after nul", "$'cla\\0junk'ude -p hi"),
            ("ansi-c newline in bash -c", "bash -c $'ls\\nclaude -p hi'"),
            ("ansi-c control newline in bash -c", "bash -c $'ls\\cjclaude -p hi'"),
            ("ansi-c split submit", "python3 tools/media_router/class1.py $'sub'$'mit' q1"),
            ("locale split agent", '$"cla"$"ude" -p hi'),
            ("locale class1 path", 'python3 tools/media_router/$"class1.py" submit q1'),
            ("locale substitution", 'echo $"$(claude -p hi)"'),
            ("pid then plain quote", "echo $$'\\' ; claude -p hi #'"),
            ("pid then plain quote in substitution", "x=$(echo $$'\\' ) ; claude -p hi # ')"),
            ("ansi-c heredoc delimiter", "cat <<$'E\\x4fF'\nx\nEOF\nclaude -p hi"),
            ("ansi-c heredoc delimiter in substitution", "x=$(cat <<$'EOF'\nx\nEOF\n) ; claude -p hi"),
            ("locale heredoc delimiter", 'cat <<$"EOF"\nx\n$EOF\nclaude -p hi\nEOF'),
            ("locale heredoc delimiter in substitution", 'x=$(cat <<$"EOF"\nx\n$EOF\nclaude -p hi\nEOF\n)'),
            ("unclosed ansi-c quote", "echo $'a\\'"),
            ("unclosed ansi-c quote in substitution", "x=$(echo $'a\\')"),
        ]
        for label, cmd in blocked_commands:
            with self.subTest(label):
                self.assert_blocked(bash_payload(cmd), msg=label)

    def test_blocks_paid_hosts_assembled_by_quote_splitting(self) -> None:
        tail = "ai" + ".com/v1"
        blocked_commands = [
            ("ansi-c split host", f"curl $'https://api.open'$'{tail}'"),
            ("locale split host", f'curl $"https://api.open"$"{tail}"'),
            ("octal dot, quote split", f"printf 'https://api\\056open''{tail}' | xargs curl"),
            ("ansi-c hex dot, quote split", f"curl $'https://api\\x2eopen''{tail}'"),
            ("percent dot, quote split", f"curl https://api%2Eopen''{tail}"),
            ("percent dot, backslash split", f"curl https://api%2Eopen\\{tail}"),
            ("percent dot, line continuation", f"curl https://api%2Eopen\\\n{tail}"),
            ("python inline", f"python3 -c 'print(\"https://api\\x2eopen''{tail}\")'"),
            ("here-string", f"curl -K - <<< 'https://api\\x2eopen''{tail}'"),
            ("here-string into python", f"python3 <<< 'x=\"https://api\\x2eopen''{tail}\"'"),
            ("heredoc body", f"curl -K - <<EOF\nhttps://api\\x2eopen{tail}\nEOF"),
        ]
        for label, cmd in blocked_commands:
            with self.subTest(label):
                payload = bash_payload(cmd)
                self.assert_blocked(payload, msg=label)
                self.assertIn("paid API host", run_guard(payload).stderr)

    def assert_all_blocked(self, commands: list[str]) -> None:
        for cmd in commands:
            with self.subTest(cmd):
                payload = bash_payload(cmd)
                self.assert_blocked(payload, msg=cmd)
                self.assertNotIn("unexpected error", run_guard(payload).stderr)

    def assert_all_allowed(self, commands: list[str]) -> None:
        for cmd in commands:
            with self.subTest(cmd):
                self.assert_allowed(bash_payload(cmd), msg=cmd)

    def test_case_patterns_inside_command_substitution(self) -> None:
        host = "curl 'https://api.open''" + "ai.com/v1'"
        blocked = []
        for run in (AGENT, SUBMIT, host):
            blocked += [
                f'echo "$(case x in x) {run} ;; esac)"',
                f"cat <<EOF\n$(case x in x) {run} ;; esac)\nEOF",
                f'echo "$(case x in\n(x|y) {run};& *) :;; esac)"',
            ]
        blocked += [
            f'echo "$(if :; then case a in a) case b in b) {AGENT};; esac; esac; fi)"',
            f'echo "$(! ca\\\nse x in x) {AGENT};; esac)"',
            'echo "$(case x in x) echo hi)"',
            # `case` is an argument here, so the ")" does close the substitution.
            f'echo "$(echo >& case x in y)" ; {AGENT} ; echo "; esac)"',
            f'echo "$([[ a && case -ef in ]])" ; {AGENT} ; echo "; esac)"',
            f'echo "$(x=(a) case x in y)" ; {AGENT} ; echo "; esac)"',
            f'echo "$(case<(x) y in z)" ; {AGENT} ; echo "; esac)"',
            f'echo "$(repeat 1 case x in x) {AGENT};; esac)"',
        ]
        self.assert_all_blocked(blocked)
        self.assert_all_allowed(
            [
                'echo "$(case $x in a) echo 1;; *) echo 2;; esac)" && git status',
                'v=$(case "$(uname)" in Linux) echo l;; (Darwin|BSD) echo d;; esac)',
                "x=$(\ncase $1 in\n  a|b)\n    echo a\n    ;;\n  *) echo b;; # don't\nesac\n)",
                'echo "$(echo case closed)"',
                "git log $(git branch | grep case)",
                "x=$(cat <<< foo\n)",
                "x=$( (cd a; ls) | wc -l )",
                'f() { echo "$(g() { echo; }; g)"; }',
                'echo "$(echo "$(echo ")")")"',
                "x=$(echo $((1<<2))\n)",
            ]
        )

    def test_nested_quotes_inside_parameter_expansion(self) -> None:
        blocked = []
        for run in (AGENT, SUBMIT):
            blocked += [
                f"echo \"${{x:-\"'\"}}\" ; {run} # '",
                f"echo ${{x:-\"'\"}} ; {run} # '",
                f"echo $\\\n{{x:-\"'\"}} ; {run} # '",
                f"echo \"$(echo \"${{x:-\"'\"}}\" ; {run} # '\n)\"",
                f'echo "${{x:-$({run})}}"',
                f"echo \"${{x:-'$({run})'}}\"",
                f"echo ${{x:-`{run}`}}",
                f"echo ${{x:-<({run})}}",
                f"echo ${{ {run}; }}",
            ]
        blocked += [
            'echo "${x:-a"',
            "echo ${x",
            # Shells disagree on where these expansions end.
            f"echo \"${{x:-'}}\" ; {AGENT} # '}}\"",
            f"echo ${{x:-{{a}} # }} ; {AGENT}",
            f'echo "$${{x:-" ; {AGENT} ; echo "}}"',
        ]
        self.assert_all_blocked(blocked)
        self.assert_all_allowed(
            [
                'echo "${x:-"a b"}" ${y:-\'q\'} "${z#"$p"}" "${a[@]}" ${#arr[@]} ${x}#y',
                'echo "${x:-{}}" "${1:-{\\"a\\": 1}}"',
                "echo \"${x:-it's}\"",
                "echo \"${x//\\\"/}\" \"${x//'a'/b}\" ${x/\\}/y}",
                'for f in *; do echo "${f%.*}"; done',
                "echo $(( ${x:-1} + 1 )) \"$$\"",
                "cat <<EOF\n${x:-don't} \"\nEOF",
            ]
        )

    def test_escaped_double_quotes_inside_double_quoted_backticks(self) -> None:
        blocked = []
        for run in (AGENT, SUBMIT):
            blocked += [
                f"echo \"`echo \\\"'\\\" ; {run} # '`\"",
                f"echo \"${{x:-`echo \\\"'\\\" ; {run} # '`}}\"",
                f"cat <<EOF\n`echo \\\"'\\\" ; {run} # '`\nEOF",
            ]
        self.assert_all_blocked(blocked)
        self.assert_all_allowed(['echo "`echo \\"it\'s\\"`"', 'echo "`git log -1`" `date`'])

    def test_wrappers_stdin_paths_and_process_substitution(self) -> None:
        blocked = []
        for run in (AGENT, SUBMIT):
            blocked += [
                f'builtin eval "{run}"',
                f'builtin -- eval "{run}"',
                f"builtin exec {run}",
                f"stdbuf --output L {run}",
                f"stdbuf --input 0 --error 0 {run}",
                f"sudo --user root {run}",
                f"sudo --group w --chdir / --prompt x {run}",
                f"sudo --us root {run}",
                f'source /dev/stdin <<< "{run}"',
                f". /dev/stdin <<EOF\n{run}\nEOF",
                f'echo "{run}" | . /dev/stdin',
                f'echo "{run}" | source /dev/fd/0',
                f"printf '%s\\n' '{run}' | source /proc/self/fd/0",
                f'echo "{run}" | source -',
                f'echo "{run}" | bash /dev/stdin',
                f'bash <(echo "{run}")',
                f'bash <\\\n(echo "{run}")',
                f'bash < <(echo "{run}")',
                f'source <(echo "{run}")',
                f'. <(printf "%s" "{run}")',
                f"cat <({run})",
                f"tee >({run})",
                f'cat <(echo "{run}") | bash',
                f'echo "{run}" | tee >(bash)',
                f'tee >(bash) <<< "{run}"',
                f'{{ bash; }} < <(echo "{run}")',
            ]
        blocked += [
            "python3 <(echo \"import os; os.system('claude -p hi')\")",
            "echo \"import os; os.system('claude -p hi')\" | python3 /dev/stdin",
            f"python3 --check-hash-based-pycs always {SUBMIT.split(' ', 1)[1]}",
            "python3 --check-hash-based-pycs never -c \"import os; os.system('claude -p hi')\"",
            "echo \"import os; os.system('claude -p hi')\" | python3 --check-hash-based-pycs always",
        ]
        self.assert_all_blocked(blocked)
        self.assert_all_allowed(
            [
                "diff <(ls a) <(ls b)",
                "source ~/.bashrc",
                ". ./env.sh <<< hi",
                'bash <(echo "git status")',
                'bash script.sh <(echo "claude notes")',
                "python3 cmp.py <(echo claude)",
                "ls | tee >(wc -l)",
                "echo '<(echo claude' | cat",
                "builtin cd /tmp",
                "sudo --user root ls",
                "stdbuf --output L ls",
                "python3 --check-hash-based-pycs always tools/media_router/class1.py quote --help",
            ]
        )

    def test_posix_sh_reads_dollar_quote_split_by_line_continuation(self) -> None:
        script = f"echo $\\\n'\\' ; {AGENT} #'"
        self.assert_all_blocked(
            [
                f"sh -c \"echo \\$\\\\\n'\\\\' ; {AGENT} #'\"",
                f"sh <<'EOF'\n{script}\nEOF",
                f'dash <<< "echo \\$\\\\\n\'\\\\\' ; {AGENT} #\'"',
                f'echo "echo \\$\\\\\n\'\\\\\' ; {AGENT} #\'" | sh',
            ]
        )

    def test_html_es6_and_three_layer_host_escapes(self) -> None:
        tail = "openai" + ".com/x"
        split_tail = "openai\\u{2e}" + "com/v1"
        for html in (
            f"fetch('https://api\\u{{2e}}{split_tail}')",
            f"https://api&#37;26#46;{tail}",
            f"https://api\\x{{2e}}{tail}",
            f"https://api\\u{{0000000002e}}{tail}",
        ):
            with self.subTest(html):
                payload = json.dumps({"tool_name": "mcp__t3-code__html_render", "tool_input": {"html": html}})
                self.assert_blocked(payload, msg=html)
                self.assertIn("paid API host", run_guard(payload).stderr)

    def test_linear_time_on_nested_shell_constructs(self) -> None:
        for label, cmd in (
            ("braced unicode", "echo '" + "\\u{2e}" * 33_000 + "'"),
            ("unclosed braced unicode", "echo '" + "\\u{0" * 50_000 + "'"),
            ("long braced unicode", "echo '\\u{" + "0" * 200_000 + "'"),
            ("percent entity", "echo '" + "&#37;26#46;" * 18_000 + "'"),
            ("parameter expansions", 'echo "' + '${x:-"a"}' * 20_000 + '"'),
            ("case blocks", "x=$(" + "case x in x) echo;; esac;" * 8_000 + ")"),
            ("nested parens", "x=$(" + "a(" * 50_000 + ")" * 50_000 + ")"),
            ("process substitutions", "cat " + "<(ls) " * 10_000),
            ("emitting process substitutions", "bash " + "<(echo ls) " * 5_000),
            ("dollar continuations", "sh -c '" + "$\\\n" * 60_000 + "'"),
            ("nested expansions", "echo " + "${x:-" * 200 + "}" * 200),
            ("nested arithmetic", "echo " + "$((" * 200 + "1" + "))" * 200),
        ):
            with self.subTest(label):
                t0 = time.monotonic()
                self.assert_allowed(bash_payload(cmd), msg=label)
                self.assertLess(time.monotonic() - t0, 2.5)

    def test_allows_class0_quote_and_false_positive_regressions(self) -> None:
        allowed_commands = [
            "printf '100%% \\057tmp\\x2fa\\n' && curl https://example.com/a%2Eb",
            "printf '\\UFFFFFFFF'",
            "echo $'it\\'s claude' && echo $'\\UFFFFFFFF' $'\\\\' # '",
            "x=$(echo $'don\\'t ) panic') && git status",
            "git commit -m $'docs: tidy\\n\\nclaude rules'",
            "find . -print0 | while IFS= read -r -d $'\\0' f; do echo \"$f\"; done",
            'echo $"hello claude" "costs 5$" /tmp/$$ /tmp/\'a\'$$\'.log\'',
            "cat <<$'EOF'\n$(claude -p hi)\nEOF",
            "python3 tools/media_router/class1.py $'quote' --provider openai",
            "echo 'a &amp; b &#46; &period; &#x2e;'",
            "python3 tools/media_router/class1.py quote --provider openai --model gpt-image-1",
            "python3 tools/media_router/class1.py \\\n  quote --provider openai",
            "python3 tools/media_router/class1.py quote --prompt 'submit button icon'",
            "git commit -m \"$(cat <<'EOF'\nfix: tidy rules\nEOF\n)\"",
            "git commit -m \"$(cat <<'EOF'\nfix: don't break rules\n1) tidy\n5\" sprite\nEOF\n)\"",
            "x=$(ls # don't\n)",
            "ls ${HOME}/.local/bin/claude",
            "rm -rf ${DIR}/codex",
            "python3 build.py && git commit -F - <<EOF\ndocs: class1 quote flow\nEOF",
            "bash setup.sh && cat > n.md <<EOF\ndon't panic\nEOF",
            "cat <<'EOF'\n$(claude -p hi)\nEOF",
            "((x = 1 << 2))",
            "command -v claude",
            "command -V codex",
            "python3 -c 'print(1<<n)'",
            "echo $((1 << SHIFT))",
            "python3 -m tools.media_router.tests.test_x",
            "git add tools/media_router/class1.py && git commit -m 'docs: explain submit flow'",
            "git commit -m 'route_media: drop image fallback'",
            "rg 'sprite_set' docs && godot --headless --script run.gd",
            "grep -E 'claude|codex|grok' AGENTS.md",
            "git commit -F - <<EOF\nClaude helped draft this\nCodex reviewed it\nEOF",
            "godot --headless --version",
            "blender --background --version",
            "git status",
            'git commit -m "update claude rules"',
            "cat .claude/settings.json",
            "python3 -m unittest discover -s evals -p 'test_*.py'",
            "python3 tools/art2d/cli.py draw spec.json",
            "python3 scripts/install.py --list-profiles",
            "script -qec 'git status' /dev/null",
            "echo 'git status' | bash",
            "uv --directory . run python3 tools/media_router/class1.py quote --help",
            "case $x in a) echo a;; *) echo b;; esac",
            "python3 evals/*.py",
            "python3 tools/media_router/class1.py quote --provider openai --model gpt-image-2.5-flare-2026-09-08 --prompt hi | python3 -m json.tool",
            "grep -rn class1 docs | python3 -c 'import sys; print(len(sys.stdin.readlines()))'",
            "rg -n claude docs | bash -c 'wc -l'",
            "grep \"don't\" notes.txt | bash scripts/count.sh",
        ]
        for cmd in allowed_commands:
            with self.subTest(cmd):
                self.assert_allowed(bash_payload(cmd), msg=cmd)

    def test_linear_time_on_many_newlines(self) -> None:
        cmd = "echo ok\n" * 15000
        t0 = time.monotonic()
        self.assert_allowed(bash_payload(cmd), msg="15k lines")
        self.assertLess(time.monotonic() - t0, 2.5)

    def test_linear_time_on_encoded_payloads(self) -> None:
        for unit in ("%2E", "\\", "\\057", "\\x2e", "\\u002e", "api%2E"):
            with self.subTest(unit=unit):
                payload = bash_payload(f"echo '{unit * (200_000 // len(unit))}'")
                t0 = time.monotonic()
                self.assert_allowed(payload, msg=f"200 KB of {unit}")
                self.assertLess(time.monotonic() - t0, 2.5)

    def test_linear_time_on_html_entities_and_dollar_quotes(self) -> None:
        units = ("&#46;", "&#x2e;", "&period;", "&amp;", "&#", "&", "&amp", "$'a'", "$'\\''", "$'\\x2e'", '$"a"', "$$", "$\\\n")
        payloads = [(unit, bash_payload("echo " + unit * (200_000 // len(unit)))) for unit in units if "&" not in unit]
        payloads += [(f"quoted {unit}", bash_payload(f"echo '{unit * (200_000 // len(unit))}'")) for unit in units if "&" in unit]
        payloads.append(("one ansi-c body", bash_payload("echo $'" + "\\'\\x2e" * 33_000 + "'")))
        payloads.append(("ansi-c in substitution", bash_payload("x=$(echo " + "$'\\''" * 40_000 + ")")))
        for label, payload in payloads:
            with self.subTest(label):
                t0 = time.monotonic()
                self.assert_allowed(payload, msg=f"200 KB of {label}")
                self.assertLess(time.monotonic() - t0, 2.5)

    def test_mcp_overrides_and_segment_matching(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            guard = make_guard(Path(tmp), {"other_mcp": "block", "overrides": {"mcp__docs": "allow", "mcp__blender_ro__inspect": "allow"}})
            for tool in ("mcp__unknown__do", "mcp__docsx__search", "mcp__blender_ro__write", "mcp__fal__run_model"):
                with self.subTest(blocked=tool):
                    self.assert_blocked(json.dumps({"tool_name": tool, "tool_input": {}}), script=guard, msg=tool)
            # "fallback" and "false" must not hit the 'fal' segment.
            for tool in ("mcp__docs__fallback_search", "mcp__docs__set_false", "mcp__blender_ro__inspect"):
                with self.subTest(allowed=tool):
                    self.assert_allowed(json.dumps({"tool_name": tool, "tool_input": {}}), script=guard, msg=tool)

    def test_paid_hosts_in_mcp_input(self) -> None:
        paid_host = "api." + "openai.com"
        with tempfile.TemporaryDirectory() as tmp:
            guard_copy = make_guard(Path(tmp), {"agent_clis": "block"})
            for label, tool, tool_input in (
                ("url", "mcp__claude-code-remote__read_documentation", {"url": f"https://{paid_host}/v1"}),
                ("html", "mcp__t3-code__html_render", {"html": f'<img src="https://{paid_host}/x">'}),
                ("nested", "mcp__t3-code__html_render", {"a": [{"b": paid_host.upper()}]}),
                ("key", "mcp__t3-code__html_render", {paid_host: 1}),
                ("after newline", "mcp__t3-code__html_render", {"html": f"see:\n{paid_host}"}),
                ("percent-encoded", "mcp__t3-code__html_render", {"html": f"https:%2F%2F{paid_host}/v1"}),
                ("hex-escaped", "mcp__t3-code__html_render", {"html": f"https:\\x2f\\x2f{paid_host}/v1"}),
                ("unicode-escaped", "mcp__t3-code__html_render", {"html": f"https:\\u002f\\u002f{paid_host}/v1"}),
                ("after backslash", "mcp__t3-code__html_render", {"html": f"\\{paid_host}"}),
                ("octal slashes", "mcp__t3-code__html_render", {"html": f"https:\\057\\057{paid_host}/v1"}),
                ("percent dot", "mcp__t3-code__html_preview", {"html": "https://" + paid_host.replace(".", "%2E", 1)}),
                ("hex dot", "mcp__t3-code__html_render", {"html": "https://" + paid_host.replace(".", "\\x2e", 1)}),
                ("encoded key", "mcp__t3-code__html_render", {"a": [{paid_host.replace(".", "\\56", 1): 1}]}),
                ("after control char", "mcp__t3-code__html_render", {"html": f"see:\x1f{paid_host}"}),
                *(
                    (f"{entity} in {tool}", tool, {"html": f'<img src="https://{encoded}/v1">'})
                    for tool in ("mcp__t3-code__html_render", "mcp__t3-code__html_preview")
                    for entity, encoded in (
                        *((e, paid_host.replace(".", e, 1)) for e in ("&#46;", "&#x2e;", "&#X2E;", "&#46", "&period;")),
                        ("&#47;", f"&#47;{paid_host}"),
                        ("letter entity", paid_host.replace("o", "&#111;", 1)),
                        ("entity-encoded percent", paid_host.replace(".", "&#37;2E", 1)),
                        ("percent-encoded entity", paid_host.replace(".", "%26%2346%3B", 1)),
                        (
                            "double-encoded srcdoc entity",
                            f'<iframe srcdoc="<img src=&quot;https://{paid_host.replace(".", "&amp;#46;", 1)}/v1&quot;>">',
                        ),
                    )
                ),
            ):
                with self.subTest(paid_host_input=label):
                    payload = json.dumps({"tool_name": tool, "tool_input": tool_input})
                    self.assert_blocked(payload, script=guard_copy, msg=label)
                    self.assertIn("paid API host", run_guard(payload, script=guard_copy).stderr)

            openai_left, openai_right = "https://api.open", "ai.com/v1"
            for label, cmd in (
                ("dash ansi-c dual-parse", "sh -c \"echo \\$'\\\\' ; claude -p hi #'\""),
                ("double-quote continuation subshell", 'echo "$\\\n(claude -p hi)"'),
                ("var assign quote-split host", f'X="{openai_left}""{openai_right}" curl x'),
                ("redirect quote-split host", f'curl x > "{openai_left}""{openai_right}"'),
            ):
                with self.subTest(extra_guard_gap=label):
                    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
                    self.assert_blocked(payload, script=guard_copy, msg=label)

            for unit in ("&#46;", "&amp;", "&#", "$'"):
                with self.subTest(linear_time=unit):
                    html = unit * (200_000 // len(unit))
                    payload = json.dumps({"tool_name": "mcp__t3-code__html_render", "tool_input": {"html": html}})
                    t0 = time.monotonic()
                    self.assert_allowed(payload, script=guard_copy, msg=f"200 KB of {unit}")
                    self.assertLess(time.monotonic() - t0, 2.5)

    def test_skill_checks(self) -> None:
        for blocked in ("fal-assets", "generate2dmedia", "meshy-3d"):
            with self.subTest(blocked=blocked):
                self.assert_blocked(
                    json.dumps({"tool_name": "Skill", "tool_input": {"skill": blocked}}),
                    msg=blocked,
                )
        for allowed in ("game-godot", "game-paid-media", "reticle-workflow:plan"):
            with self.subTest(allowed=allowed):
                self.assert_allowed(
                    json.dumps({"tool_name": "Skill", "tool_input": {"skill": allowed}}),
                    msg=allowed,
                )

    def assert_asks(self, raw_input: str, *, script: Path, msg: str = "") -> None:
        proc = run_guard(raw_input, script=script)
        self.assertEqual(proc.returncode, 0, f"{msg}: {proc.stderr}")
        self.assertTrue(proc.stdout, f"Expected a prompt for {msg or raw_input!r}")
        output = json.loads(proc.stdout)["hookSpecificOutput"]
        self.assertEqual((output["hookEventName"], output["permissionDecision"]), ("PreToolUse", "ask"))
        self.assertIn("[class1_guard]", output["permissionDecisionReason"])

    def test_default_policy(self) -> None:
        blocked = [
            "fal-client run x", "replicate run x", "npx vercel deploy", "vercel deploy", "aws ec2 run-instances", "terraform apply",
            *(f"curl https://api.{h}/v1" for h in ("openai" + ".com", "godaddy" + ".com", "namecheap" + ".com", "tripo3d" + ".ai")),
            "claude -p hi; vercel deploy",
        ]  # fmt: skip
        asks = [
            "claude -p hi", "codex exec hi", "agy -p hi", "gemini -p hi", "opencode run hi", "npx @google/gemini-cli -p hi",
            "npx -y @openai/codex@latest exec hi", "codex exec --version-ish",
        ]  # fmt: skip
        allowed = [
            "codex --version", "claude --help", "claude plugin validate .", "claude mcp list", "codex login status",
            "codex exec --help", "vercel --version", "git status",
        ]  # fmt: skip
        mcp_blocked = ("mcp__fal__run", "mcp__suno__audio-create", "mcp__godaddy__buy", "mcp__shop__buy_domain")
        with tempfile.TemporaryDirectory() as tmp:
            guard = make_guard(Path(tmp))
            for cmd in blocked:
                with self.subTest(blocked=cmd):
                    self.assert_blocked(bash_payload(cmd), script=guard, msg=cmd)
            for cmd in asks:
                with self.subTest(asks=cmd):
                    self.assert_asks(bash_payload(cmd), script=guard, msg=cmd)
            for cmd in allowed:
                with self.subTest(allowed=cmd):
                    self.assert_allowed(bash_payload(cmd), script=guard, msg=cmd)
            for tool in mcp_blocked:
                with self.subTest(blocked=tool):
                    self.assert_blocked(json.dumps({"tool_name": tool, "tool_input": {}}), script=guard, msg=tool)
            for tool in ("mcp__github__get_issue", "mcp__claude_ai_Google_Drive__search_files", "mcp__blender__get_scene_info"):
                with self.subTest(allowed=tool):
                    self.assert_allowed(json.dumps({"tool_name": tool, "tool_input": {}}), script=guard, msg=tool)

    def test_mentioning_a_paid_host_is_not_a_call(self) -> None:
        host = "api." + "openai.com"
        mentions = [
            f"grep -rn {host} .",
            f"rg {host} packs | head -5",
            f"git commit -m 'block {host}'",
            f"git commit -m \"$(cat <<'EOF'\nblock {host}\nEOF\n)\"",
            f"git log -S {host}",
            f"echo 'see {host}' >> NOTES.md",
            f"cat > notes.md <<'EOF'\n{host}\nEOF",
        ]
        calls = [
            f"echo https://{host}/v1 | xargs curl",
            f"grep x f && curl https://{host}/v1",
            f'echo "$(curl https://{host}/v1)"',
            f"cat <(curl https://{host}/v1)",
            f"cat <<EOF\n$(curl https://{host}/v1)\nEOF",
            f"echo 'curl https://{host}/v1' | bash",
            f"echo hi > /dev/tcp/{host}/443",
            f"rg --pre curl https://{host}/v1",
            f"git clone https://{host}/x",
            f"git -c alias.x='!curl https://{host}' x",
        ]
        for cmd in mentions:
            with self.subTest(mention=cmd):
                self.assert_allowed(bash_payload(cmd), msg=cmd)
        for cmd in calls:
            with self.subTest(call=cmd):
                self.assert_blocked(bash_payload(cmd), msg=cmd)

    def test_config_choices_and_overrides(self) -> None:
        config = {
            "paid_apis": "ask",
            "domains_hosting": "block",
            "agent_clis": "allow",
            "overrides": {
                "vercel": "allow",
                "api.vercel" + ".com": "allow",
                "api.example" + ".com": "block",
                "butler": "ask",
                "mcp__suno": "block",
                "mcp__shop__search_domain": "allow",
                "fal" + ".run": "allow",
            },
        }
        mcp = lambda tool: json.dumps({"tool_name": tool, "tool_input": {}})  # noqa: E731
        with tempfile.TemporaryDirectory() as tmp:
            guard = make_guard(Path(tmp), config)
            curl = lambda host: bash_payload(f"curl https://{host}/v1")  # noqa: E731
            for payload in (
                bash_payload("vercel deploy"), curl("api.vercel" + ".com"), bash_payload("codex exec hi"),
                curl("queue.fal" + ".run"), mcp("mcp__shop__search_domain"),
            ):  # fmt: skip
                with self.subTest(allowed=payload):
                    self.assert_allowed(payload, script=guard)
            for payload in (curl("api.openai" + ".com"), bash_payload("butler push x"), mcp("mcp__meshy__make")):
                with self.subTest(asks=payload):
                    self.assert_asks(payload, script=guard)
            for payload in (
                curl("api.example" + ".com"), curl("eu.api.example" + ".com"), curl("api.godaddy" + ".com"), bash_payload("netlify deploy"),
                mcp("mcp__suno__create"), mcp("mcp__shop__buy_domain"), bash_payload(f"curl https://{'api.openai' + '.com'}; netlify deploy"),
            ):  # fmt: skip
                with self.subTest(blocked=payload):
                    self.assert_blocked(payload, script=guard)

    def test_submit_is_blocked_whatever_the_config_says(self) -> None:
        config = dict.fromkeys(("paid_apis", "domains_hosting", "agent_clis", "other_mcp"), "allow")
        with tempfile.TemporaryDirectory() as tmp:
            guard = make_guard(Path(tmp), {**config, "overrides": {"class1.py": "allow", "class1": "allow"}})
            self.assert_allowed(bash_payload("codex exec hi"), script=guard)
            self.assert_blocked(bash_payload(SUBMIT), script=guard)

    def test_invalid_config_blocks_every_category(self) -> None:
        for label, config in (
            ("corrupt", "{broken"),
            ("list", []),
            ("unknown key", {"paid_api": "allow"}),
            ("bad action", {"agent_clis": "yes"}),
            ("unhashable action", {"agent_clis": ["allow"]}),
            ("bad overrides", {"overrides": ["vercel"]}),
            ("catch-all override", {"overrides": {"mcp__": "allow"}}),
            ("empty override", {"overrides": {"": "allow"}}),
        ):
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                guard = make_guard(Path(tmp), config)
                self.assert_blocked(bash_payload("codex exec hi"), script=guard, msg=label)
                self.assertIn("is invalid", run_guard(bash_payload("codex exec hi"), script=guard).stderr)
                self.assert_allowed(bash_payload("git status"), script=guard, msg=label)
                show = subprocess.run([sys.executable, "-B", str(guard), "--show"], text=True, capture_output=True, timeout=5, check=False)
                self.assertEqual(show.returncode, 1, show.stdout)

    def test_shell_changes_to_the_config_ask_first(self) -> None:
        path = f".claude/hooks/{CONFIG_NAME}"
        with tempfile.TemporaryDirectory() as tmp:
            guard = make_guard(Path(tmp), {"agent_clis": "allow"})
            for cmd in (f"echo '{{}}' > {path}", f"rm {path}", f"sed -i s/block/allow/ {path}", f"cp x .claude/hooks/guard_con''fig.json", f"bash -c 'rm {path}'"):
                with self.subTest(cmd):
                    self.assert_asks(bash_payload(cmd), script=guard, msg=cmd)
            for cmd in (f"cat x 2>&1 > {path}", f"cat {path} > {path}", f"echo x &> {path}", f"echo x >& {path}", f"cat {path} 2>&1 | tee {path}"):
                with self.subTest(cmd):
                    self.assert_asks(bash_payload(cmd), script=guard, msg=cmd)
            for cmd in (f"cat {path}", f"git add {path}", f"cat {path} 2>&1", f"ls -la .; cat {path} 2>/dev/null"):
                with self.subTest(cmd):
                    self.assert_allowed(bash_payload(cmd), script=guard, msg=cmd)
            show = subprocess.run([sys.executable, "-B", str(guard), "--show"], text=True, capture_output=True, timeout=5, check=False)
            self.assertEqual(show.returncode, 0, show.stderr)
            self.assertEqual(json.loads(show.stdout)["agent_clis"], "allow")


if __name__ == "__main__":
    unittest.main()
