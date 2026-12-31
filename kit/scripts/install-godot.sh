#!/usr/bin/env bash
# SessionStart hook: puts Godot 4.8 on PATH in cloud sessions. Does nothing on your own computer.
set -euo pipefail
[ "${CLAUDE_CODE_REMOTE:-}" = true ] || exit 0

# Claude only sees a SessionStart hook's stdout, and only when it exits 0. check.sh still fails without Godot.
fail() { echo "Godot 4.8 was NOT installed: $1. scripts/check.sh cannot pass in this session."; exit 0; }

bin="$HOME/.local/bin"
[ -z "${CLAUDE_ENV_FILE:-}" ] || echo "export PATH=\"$bin:\$PATH\"" >> "$CLAUDE_ENV_FILE"
if [[ "$("$bin/godot" --version 2>/dev/null)" == 4.8.stable.official* ]]; then exit 0; fi
name=Godot_v4.8-stable_linux.x86_64
sha=3b56f9fe8f0ea24c9af9ed820d6f7897664aef4aa0fba5fa8cfc2ed6022782bba1a7a1ca69b940e680b0e942b3e154c651db1609c9eb9c96f31f2fad8352193b
tmp=$(mktemp -d) || fail "no temporary folder"
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --connect-timeout 15 --max-time 240 --retry 3 --retry-max-time 240 -o "$tmp/$name.zip" \
  "https://github.com/godotengine/godot/releases/download/4.8-stable/$name.zip" || fail "the download failed"
echo "$sha  $tmp/$name.zip" | sha512sum -c --status || fail "the download has the wrong SHA-512"
python3 -m zipfile -e "$tmp/$name.zip" "$tmp" || fail "the download could not be unpacked"
install -D -m 755 "$tmp/$name" "$bin/godot" || fail "could not write to $bin"
[[ "$("$bin/godot" --version 2>/dev/null)" == 4.8.stable.official* ]] || fail "the installed Godot does not start"
