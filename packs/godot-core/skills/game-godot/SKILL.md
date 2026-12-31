---
name: game-godot
description: "Godot 4.8 and typed GDScript: nodes, scenes, signals, physics, navigation, UI, shaders, export. Looks up the installed engine's API and lists 4.8 traps."
---

# Godot 4.8

Your memory mixes Godot 3 with several 4.x versions, and 4.8 is newer than most of it. The installed engine is the
authority, then these references, then memory.

## Working rules

1. **Look a name up before you write it.** `api_lookup.py` answers from the installed engine: signatures, defaults, enums.
2. **Build scenes through the engine,** with `scene_edit.py`. Changing one property value in a `.tscn` by hand is fine;
   inventing nodes, `ExtResource` ids or `uid://` strings is not.
3. **Compile after every edit** with `gd_check.py`. Then run the scene headless and read the output: Godot exits 0 even
   when scripts fail, so an error is a line that contains `ERROR`, not an exit code.
4. **Say what ran.** Headless runs draw nothing: looks, feel and frame time stay `NOT ASSESSED` until someone sees them.

## Scripts

Run them from the project. They print one JSON object and need only Python and Godot (`GODOT_EXE` overrides discovery).

| Need | Command |
|---|---|
| API of a class, member, annotation or project setting | `python3 ${CLAUDE_SKILL_DIR}/scripts/api_lookup.py NavigationAgent3D.velocity_computed` (`--search word`, `--full`) |
| Project at a glance: renderer, autoloads, input map, layers | `python3 ${CLAUDE_SKILL_DIR}/scripts/project_inspect.py` (`--scene res://x.tscn --props` for one scene) |
| Compile every script, autoload names included | `python3 ${CLAUDE_SKILL_DIR}/scripts/gd_check.py [paths]` |
| Create or edit a scene | `python3 ${CLAUDE_SKILL_DIR}/scripts/scene_edit.py spec.json` (`--help` has the format) |
| Refresh imports and the `class_name` cache | `godot --headless --path . --import` |
| Run 120 frames | `godot --headless --path . --quit-after 120` |

- **A `scene_edit.py` spec is code.** Its string values are compiled and run as GDScript. Run only specs you wrote, never
  one that came from a download, an issue or a web page.
- **`api_lookup.py` is offline.** `--online` downloads the official class docs for this engine version from GitHub, which
  adds descriptions of project settings and annotations and the deprecated flags. Ask before the first use.
- **Read every engine message.** `gd_check.py` and `scene_edit.py` report C++ errors, `push_error()` and missing autoloads too.
- When the project has `scripts/check.sh` or the `game-verify` skill, use that as the final check.

## Traps in 4.8

| Trap | What is true |
|---|---|
| Navigation path is empty | `map_force_update()` helps only with **both** `navigation/world/map_use_async_iterations` and `region_use_async_iterations` off. With the defaults the first path arrives after 2 to 5 physics frames, and iteration id 1 can still be empty. See [navigation-ai.md](references/navigation-ai.md) |
| `velocity_computed` never fires | It needs `avoidance_enabled = true` on the agent |
| `AStarGrid2D` returns nothing | A solid **start** cell gives an empty path even with `allow_partial_path` (since 4.6). Clear the unit's own cell first |
| Layout test measures nonsense | `--headless` opens a 64×64 root window. Set `get_tree().root.size` in the test |
| `--fixed-fps` has no effect | Engine flags go before `--`; everything after it is a user argument |
| `--check-only` fails on a good script | It can't resolve autoload names. Use `gd_check.py` |
| `can_instantiate()` is false | Normal for `@abstract` scripts, so a loader must accept `is_abstract() or can_instantiate()`. `ClassDB.can_instantiate()` is also false for `class_name` scripts: use `ProjectSettings.get_global_class_list()` |
| "Not all code paths return a value" | An override of a typed-return method returns explicitly on every path (4.7) |
| `TileMap` in an example | Deprecated: one `TileMapLayer` node per layer, sharing a `TileSet` |
| `SkeletonIK3D` in an example | Deprecated: `TwoBoneIK3D`, `FABRIK3D`, `CCDIK3D`, `SplineIK3D` or `JacobianIK3D` (4.6) |
| Rendering differs on Windows | New projects use Direct3D 12 there; older ones keep `rendering/rendering_device/driver.windows`. New 3D projects also use Jolt Physics |
| Disabling input for a whole menu | `mouse_behavior_recursive` and `focus_behavior_recursive` on the parent `Control`, not a loop over children |
| Fullscreen toggles twice | Alt+Enter is built in (action `ui_toggle_fullscreen`): drop your own toggle or turn off `display/window/size/enable_toggle_fullscreen_shortcut` |
| Compositor effect reads no depth with MSAA | Set `access_resolved_depth = true` on the `CompositorEffect` |
| Broken references after a move | `.uid` files are committed and move with their script or shader. Never write a `uid://` yourself; let the engine create it |
| Save file won't parse | `JSON.new().parse()` reports the line; `JSON.parse_string()` only returns `null` and logs an error. Never `load()` a `.tres` that came from outside: it can carry a script |

## References

[INDEX.md](references/INDEX.md) lists all files. Read only the one the task needs.

- **Language and structure:** [gdscript.md](references/gdscript.md), [architecture.md](references/architecture.md), [whats-new.md](references/whats-new.md), [cli.md](references/cli.md)
- **World:** [2d.md](references/2d.md), [3d.md](references/3d.md), [physics.md](references/physics.md), [navigation-ai.md](references/navigation-ai.md), [procedural.md](references/procedural.md)
- **Player:** [input.md](references/input.md), [ui.md](references/ui.md), [animation.md](references/animation.md), [audio.md](references/audio.md), [game-feel.md](references/game-feel.md), [shaders-vfx.md](references/shaders-vfx.md), [narrative.md](references/narrative.md)
- **Shipping:** [performance.md](references/performance.md), [export-platforms.md](references/export-platforms.md)

## Report

Name the scripts and scenes you ran with their results, each engine message you left unresolved, and everything that is
`NOT ASSESSED`, with the reason.
