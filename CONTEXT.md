# CONTEXT.md — Domain Glossary

Canonical terms for Free to Win Skills. Link here from specs, plans, and skills instead of redefining terms elsewhere.

## Core Terms

- **Class 0:** Any skill, script, generator, or deterministic tool that runs locally at **$0 cost** with no paid APIs or vendor subscription quota (procedural code art, offline image/map/3D processing, headless Blender, loopback-only ComfyUI, local ffmpeg).
- **Class 1:** Any skill, tool, MCP server, or CLI route that **spends money or consumes vendor quota** (image/video/3D/audio APIs, resume calls, quota-backed vendor CLIs). Agents run `class1.py quote` only; the user runs `class1.py submit <quote_id>` in their own terminal.
- **Guard Settings:** `.claude/hooks/guard_config.json` in a game project, written by `/game-setup-project`. Sets `block`, `ask` or `allow` for paid APIs, domains and hosting, other agent CLIs, and other MCP tools. It never unblocks `class1.py submit`.
- **Pack:** A composable directory under `packs/` bundling skills, rules, agents, hooks, data files, and settings fragments for one domain slice.
- **Profile:** A named combination of packs (and optional `kit/` and `tools/` entries) defined in `packs/profiles.json` and installed into a target game repo by `scripts/install.py`, tracked via `.ftw-lock.json`.
- **Named Evidence Gate:** The verification contract for feel, visual, shader, and audio tasks where strict RED/GREEN unit tests do not fit. Stored under `docs/evidence/<date>-<slug>/` with `build_sha`, `seed`, `input_script`, captures, and `verdict.md`. Feel gates can only be passed by the user.
- **Provenance Label:** One of `source read` (read only, nothing executed), `synthetic test` (ran on test scene or fake service), or `real run` (executed real build and inspected output). Only `real run` supports "works" for that scenario.
- **Verdict Precedence:** `FAIL > NOT ASSESSED > PASS_WITH_NOTES > PASS`. Missing input never becomes a pass.
- **Own Calls:** Every player-noticeable choice, or choice later work must match, that the design document did not settle — listed one line each with file and value for the user to keep or change.
- **Keep Pins:** Values locked from user playtest feedback (e.g., `dash_speed 14`). Drift is checked mechanically before edits.
- **Mode A Bridge:** Clean-room, debug-only Godot 4.8 `--script res://debug/boot.gd` runtime driver using atomic `.tmp`-rename command files (no open port, no `project.godot` entry, excluded from release packs).
- **Oracle:** The cheapest mechanical check suited to a failure class.
- **Mutant:** A single deliberate defect planted in a throwaway copy to prove a checker fails for the exact right reason.

## Invariants

- Core hooks, `scripts/install.py`, and bundle evals remain Python stdlib-only.
- Every Free to Win skill uses the `game-*` prefix; descriptions stay ≤200 chars, `SKILL.md` ≤140 lines, total listed chars ≤3,000.
- Class-1 skills carry `disable-model-invocation: true` and never grant Bash in `allowed-tools`.
- `tools/art2d/` never imports `tools/media_router/` or network libraries.

## Terms to Avoid (Trigger Collisions)

Do not use these phrases in Free to Win skill descriptions (owned by Reticle or Claude Code bundled skills):
- **Reticle:** `before building`, `brainstorm`, `grill`, `design decisions`, `requirements`, `implementation spec`, `execution plan`, `questionnaire`, `approved plan`, `implement tasks`, `pre-flight`, `review cap`, `closeout`, `code changes`, `bugfixes`, `with tests`, `red-green`, `seam`, `bug`, `flaky`, `root cause`, `verify`, `empirical`, `module boundaries`, `ADR`, `refactor`, `domain vocabulary`, `friction`, `observations`.
- **Bundled names:** `design`, `run`, `verify`, `debug`, `review`, `batch`, `motion`, `ship`, `steward`.
