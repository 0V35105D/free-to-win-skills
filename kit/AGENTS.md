<!-- Copy to the game's root as AGENTS.md, next to a CLAUDE.md that holds only "@AGENTS.md". Fill in the first section. -->
# AGENTS.md

## This game

<!-- One line on the game. Then links to the design document, the current plan and docs/evidence/. -->
Godot 4.8, typed GDScript. The project is in `game/`, the tools are in `scripts/`.

## Rules

- Make the smallest change that fully does the task. Never cut validation, error handling, security or accessibility.
- Don't invent mechanics, numbers or lore. Gaps go in the design document's open questions.
- Type everything. `untyped_declaration` stays at 2 (error) and `check.sh` fails without it.
- Never commit secrets, and never make a paid call. The user makes those.

## Check

- `scripts/check.sh` must pass before every commit. It ends with `N passed, 0 failed`.
- Our runner, `game/tests/run.gd`, is the only test tool. Ignore any advice to use GdUnit4 or another framework.
- Tests are `func test_*() -> bool` in `game/tests/test_*.gd`. They pass only by returning `true` with no engine error
  logged and nothing leaked. Each suite takes the scene tree: `func _init(tree: SceneTree) -> void`.
- For screenshots, input scripts and release packs, use the `game-verify` skill.

## Feel and visuals

A test can't judge feel, looks, shaders or sound. These need a Named Evidence Gate, declared in the plan and stored in
`docs/evidence/<date>-<slug>/`: `build_sha`, `seed`, `input_script`, the captures and `verdict.md`.

- Verdicts rank `FAIL > NOT ASSESSED > PASS_WITH_NOTES > PASS`. Missing evidence is `NOT ASSESSED`, never a pass.
- Only the user can pass a feel gate. A capture is out of date once the scene changes.
- Say where each claim comes from: `source read`, `synthetic test` or `real run`. Only `real run` supports "works".

## Own calls

List every choice a player could notice, or later work must match, that the design document didn't settle: one line each
with file and value. The user keeps or changes them before merging.

## Where things are recorded

Use only Reticle's three status files (`STATUS.md`, `HANDOFF.md`, `MODLOG.md`) plus `CONTEXT.md` for terms. Don't add
another progress file, task list or log.

## Godot 4.8 pitfalls

- **Hangs:** a script error in an awaited function can leave Godot waiting forever. Start it with `timeout -k 5 <seconds>`.
- **Screenshots:** `--headless` draws nothing, and `--headless` with `--write-movie` crashes. Use `scripts/capture.sh`.
- **Imports:** `--import` can exit 0 after a failed import. Look for `valid=false` in the `.import` files.
- **Shaders** compile on first use, so loading a broken one logs nothing. `check.sh` forces the compile.
- **`.uid` files:** commit them, and move each one with its script. Never write a `uid://` by hand.
- **Navigation:** after a bake, paths can stay old for several frames. Turn off `navigation/world/map_use_async_iterations`
  and `region_use_async_iterations`, then call `NavigationServer3D.map_force_update(map)` after a blocking bake.
- **Arguments:** Godot ignores engine flags after `--`, so `--fixed-fps 60` goes before it.
- **Releases:** exclude `debug/*` in every export preset, then run `scripts/scan-pack.py` on the exported pack.
