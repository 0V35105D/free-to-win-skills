#!/usr/bin/env bash
# Takes a screenshot of a scene without opening a window. Exit codes: 0 captured, 1 failed, 2 bad usage, 3 not verified.
set -euo pipefail

usage() {
  echo "usage: capture.sh --out shot.png [--project game] [--scene res://x.tscn] [--frames 30] [--width 1280] [--height 720] [--movie clip.avi]" >&2
  exit 2
}

project="$(dirname "$0")/../game" scene="" out="" frames=30 width=1280 height=720 movie=""
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || usage
  case "$1" in
    --project) project=$2 ;;
    --scene) scene=$2 ;;
    --out) out=$2 ;;
    --frames) frames=$2 ;;
    --width) width=$2 ;;
    --height) height=$2 ;;
    --movie) movie=$2 ;;
    *) usage ;;
  esac
  shift 2
done
[[ "$out" == *.png && "$frames" =~ ^[1-9][0-9]*$ && "$width" =~ ^[1-9][0-9]*$ && "$height" =~ ^[1-9][0-9]*$ ]] || usage
[[ -z "$movie" || "$movie" == *.avi ]] || usage

command -v gamescope >/dev/null || { echo "NOT VERIFIED: gamescope missing"; exit 3; }
command -v godot >/dev/null || { echo "NOT VERIFIED: godot missing"; exit 3; }

# An old file must never pass for a new one.
out=$(realpath -m "$out")
mkdir -p "$(dirname "$out")"
rm -f "$out"
engine=(--path "$project" --display-driver x11 --audio-driver Dummy --resolution "${width}x${height}")
if [ -n "$movie" ]; then
  movie=$(realpath -m "$movie")
  mkdir -p "$(dirname "$movie")"
  rm -f "$movie"
  engine+=(--write-movie "$movie" --fixed-fps 60)
fi

# gamescope exits 0 whatever happens inside it, so only the FTW_CAPTURE_OK line counts.
code=0
log=$(timeout -k 5 120 gamescope --backend headless -W "$width" -H "$height" -w "$width" -h "$height" -- \
  godot "${engine[@]}" --script "$(realpath "$(dirname "$0")")/capture.gd" -- \
  "--scene=$scene" "--out=$out" "--frames=$frames" 2>&1) || code=$?

fail() { echo "$log"; echo "FAIL: $*"; exit 1; }
[ "$code" -eq 0 ] || fail "gamescope exited with $code (124 means it timed out)"
blank=$(grep '^FTW_CAPTURE_FAIL ' <<<"$log" | tail -n 1) || true
[ -z "$blank" ] || fail "${blank#FTW_CAPTURE_FAIL }"
sentinel=$(grep -E '^FTW_CAPTURE_OK .+ [0-9]+x[0-9]+ true$' <<<"$log" | tail -n 1) || true
[ -n "$sentinel" ] || fail "no FTW_CAPTURE_OK line, so nothing was captured"
[[ "$sentinel" == "FTW_CAPTURE_OK $out "* ]] || fail "the capture went to another file: $sentinel"
[ -s "$out" ] || fail "$out was not written"
[ -z "$movie" ] || [ -s "$movie" ] || fail "$movie was not written"
grep -E '(^| )ERROR:' <<<"$log" || true  # Shown, not fatal: check.sh is the error gate.
echo "$sentinel"
