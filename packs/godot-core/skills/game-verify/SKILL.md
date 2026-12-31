---
name: game-verify
description: Use for a Godot screenshot, gamescope or movie capture, command-file driver, pack scan, mutant, or choosing the oracle that proves a Godot change works. Not for web games.
---

# Game Verify (Godot 4.8)

Prove a change with the cheapest check that could fail, then say exactly what was proved.

## 1. Pick the oracle

| Question | Tool |
| --- | --- |
| Does everything load, compile and pass its tests? | `scripts/check.sh` |
| Does the wiring work: input, buttons, scene changes? | Command-file driver (Mode A) |
| Does it look right? | `scripts/capture.sh`, then open the image |
| Is the debug driver out of the release? | `scripts/scan-pack.py` |
| Does it feel good? | Only the user can say |

More kinds of failure, and what each check can't see: [oracles.md](references/oracles.md).

## 2. Use it

**Check.** Ends with `N passed, 0 failed`. Anything else is a failure, including exit code 0 without that line.

```bash
scripts/check.sh
```

**Screenshot.** Only the `FTW_CAPTURE_OK` line counts, because `gamescope` exits 0 whatever happens inside it.

```bash
scripts/capture.sh --out docs/evidence/<date>-<slug>/shop.png --scene res://shop.tscn --frames 60
```

| Exit code | Meaning |
| --- | --- |
| 0 | Captured, and the frame isn't blank. It can still be wrong, so open it. |
| 1 | Failed: blank frame, missing file or crash |
| 2 | Bad arguments |
| 3 | `NOT VERIFIED: gamescope missing`. Report it as not assessed. |

Add `--movie clip.avi` for a recording. Judge images with the `visual-judge` agent, and don't tell it what you expect.

**Driver.** Starts the game paused and runs your command files tick by tick. Verbs, conditions and a client recipe:
[mode-a-bridge.md](references/mode-a-bridge.md).

```bash
timeout -k 5 120 godot --headless --fixed-fps 60 --path game --script res://debug/boot.gd -- --agent-dir="$dir"
```

**Release.** Put `debug/*` in the preset's `exclude_filter`, export, then scan. A game file named `boot.gd` also fails
the scan, so give it another name.

```bash
scripts/scan-pack.py build/game.pck
```
(Exit `0` clean, `1` debug driver found or unreadable, `2` `NOT VERIFIED` without Python 3.14.)

## 3. Prove the check can fail

Before trusting a new or edited check, plant one fault in a throwaway copy and watch it fail for that exact reason:
[mutation-bench.md](references/mutation-bench.md).

When a check fails on its first real use, suspect the check first. Work out the answer again from the raw log or
`trace.jsonl` before editing the game.

## 4. Report

- **Where it comes from:** label every claim `source read`, `synthetic test` or `real run`. Only `real run` supports
  "works", and only for the scenario you ran.
- **Verdict:** `FAIL > NOT ASSESSED > PASS_WITH_NOTES > PASS`. The worst part decides. Missing input is `NOT ASSESSED`.
- **Images:** write "Observed: …" with the file and commit, or "Not verified: …" with the reason. A capture is out of
  date once the scene changes.
- **Feel, visuals, shaders and sound:** store the evidence in `docs/evidence/<date>-<slug>/` with `build_sha`, `seed`,
  `input_script`, the captures and `verdict.md`. Only the user can pass a feel gate.

## Never

- Take a screenshot with `--headless`, or combine it with `--write-movie`.
- Register `boot.gd` or `agent_bridge.gd` in `project.godot`.
- Loosen a check to get a pass, or count a skipped check as passed.
- Report frame rate from `gamescope`. It is capped, so measure in a real window.
