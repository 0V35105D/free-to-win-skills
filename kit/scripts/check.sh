#!/usr/bin/env bash
# The one check. Every task ends with this passing.
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { echo "FAIL: $*"; exit 1; }

# Godot 4.8 prints "N ObjectDB instances were leaked at exit"; older builds left out "were".
bad='ERROR:|Parse Error|Failed to load|Leaked instance|ObjectDB instances? (was |were )?leaked|leaked at exit|were leaked|\borphan(s|ed)?\b'

# Runs Godot on the game and leaves its output in $log. The exit code alone is not proof.
run() {
  local name=$1 code=0
  shift
  log=$(timeout -k 5 300 godot --headless --path game "$@" 2>&1) || code=$?
  if [ "$code" -eq 124 ] || [ "$code" -eq 137 ]; then echo "$log"; fail "$name timed out"; fi
  if [ "$code" -ne 0 ]; then echo "$log"; fail "$name exited with $code"; fi
  if grep -qE "$bad" <<<"$log"; then echo "$log"; fail "$name logged an error or a leak"; fi
}

[ -f game/project.godot ] || fail "game/project.godot is missing"
command -v godot >/dev/null || fail "godot is not on PATH"
version=$(timeout -k 5 30 godot --version 2>/dev/null | tail -n 1) || true
[[ "$version" == 4.8.stable.* ]] || fail "need Godot 4.8.stable, found '$version'"

run import --import
if grep -rl --include='*.import' --exclude-dir=.godot '^valid=false' game; then fail "the files above did not import"; fi

# An early quit(0) exits cleanly without a summary, so the summary is required.
run tests --script res://tests/run.gd
summary=$(grep -E '^[0-9]+ passed, [0-9]+ failed$' <<<"$log" | tail -n 1) || true
if ! [[ "$summary" =~ ^[1-9][0-9]*\ passed,\ 0\ failed$ ]]; then echo "$log"; fail "no 'N passed, 0 failed' line from the runner"; fi
echo "$summary"
