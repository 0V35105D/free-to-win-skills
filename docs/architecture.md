# Architecture

How the parts of Free to Win Skills fit together. Terms are defined in [CONTEXT.md](../CONTEXT.md).

## Layout

| Path | Holds |
| --- | --- |
| `packs/` | Skills, rules, agents, and hooks, grouped into packs. `packs/profiles.json` combines packs into profiles |
| `tools/` | Command-line tools that the skills call. Each works on its own |
| `kit/` | Files copied into a Godot game: the check script, test runner, screenshot capture, and debug bridge |
| `scripts/install.py` | Copies a profile into a game and records it in `.ftw-lock.json` |
| `evals/` | Tests for everything above |

A game gets plain committed files, not a user-level plugin, so cloud sessions and teammates see the same setup.
`install.py check` reports any installed file that has changed.

## Tools

| Tool | Does | Needs |
| --- | --- | --- |
| `art2d` | Pixel art, sprite sheets, autotiles, maps; exports to Godot and web | Pillow, NumPy |
| `art3d` | Checks, renders, and exports models | Blender 5.3 |
| `materials` | Validates and bakes procedural materials; holds the recipe pool | Material Maker 1.8 |
| `art_local` | ComfyUI on this computer only; contact sheets and trailers | ComfyUI, ffmpeg |
| `web_proto` | Scaffolds and checks browser prototypes | Node.js |
| `design_math` | Balance formulas | Python |
| `media_router` | Quotes paid media; the user submits | Python, a provider account |

`art3d` and `materials` share exit codes: `0` ship, `10` ship with notes, `20` do not ship, `3` the backend crashed.

## Spending

Free tools (Class 0) and paid ones (Class 1) are kept apart in five layers:

1. **Keys stay away from agents.** No paid key belongs in the repository, a `.env` file, or an agent's environment. This
   is the real boundary; the other layers catch mistakes.
2. **One paid command.** `class1.py quote` is free and offline. `class1.py submit` runs only for a person at a terminal,
   checks a spending cap, and writes a ledger.
3. **Permission rules** in `.claude/settings.json` deny `submit` and ask before an edit to `.claude/`.
4. **The guard hook** reads each command, MCP call, and skill call, and applies `.claude/hooks/guard_config.json`. An
   invalid file blocks every paid category. The guard cannot see what a script does once it runs.
5. **The paid skill** never starts by itself. The user types `/game-paid-media`.

`ask` also stops a command in bypass-permissions mode. In a headless `claude -p` run nobody can answer, so the command is
refused.

## Reticle

[Reticle](https://github.com/0V35105D/reticle) covers planning, building, testing, and debugging; these skills cover the
game. Skill descriptions avoid Reticle's trigger phrases, and `evals/test_bundle.py` enforces that. Without Reticle, the
short rule in `packs/meta/rules/process-fallback.md` applies.

## Checks

- Every check must be shown to fail: plant one defect in a throwaway copy and confirm it fails for the right reason.
- Missing evidence is `NOT ASSESSED`, never a pass. Only a person can say that a game feels right.
- The debug bridge opens no port, is not in `project.godot`, and must not appear in a release export.
