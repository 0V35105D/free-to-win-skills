# Godot 4.8: command line

Always pass `--headless` for automated runs. It implies the dummy display and audio drivers, and nothing renders.
On Windows use the `*_console.exe` build so stdout and the exit code reach your shell.

| Goal | Command |
|---|---|
| Version | `godot --version` → `4.8.stable.official.<hash>` |
| Import assets, build `.godot/` caches | `godot --headless --path P --import` |
| Run main scene for N frames | `godot --headless --path P --quit-after 120` |
| Run a given scene | `godot --path P res://levels/l1.tscn` (or `--scene uid://…`) |
| Run a tool script | `godot --headless --path P -s res://tools/x.gd -- user args` (script `extends SceneTree` or `MainLoop`), or `--main-loop ClassName` for a global class |
| Parse-check one script | `godot --headless --path P --check-only -s res://a.gd` (exit code 1 on errors). **A script that names an autoload fails here although it is correct:** use `scripts/gd_check.py` |
| Export | `--export-release "<preset>" out/game.exe`, `--export-debug`, `--export-pack` (.pck/.zip), `--export-patch` (+ `--patches a.pck,b.pck`) |
| Android build template | `--install-android-build-template` together with `--export-*` |
| API dump | `--dump-extension-api[-with-docs]`, `--doctool <dir>`, `--gdscript-docs res://src`, `--validate-extension-api old.json` (GDExtension compatibility) |
| Debug visuals while running | `--debug-collisions`, `--debug-paths`, `--debug-navigation`, `--debug-avoidance` |
| Local stdout debugger / breakpoints | `-d`, `-b res://p.gd:12,res://q.gd:40` |
| Remote debug to an editor | `--remote-debug tcp://127.0.0.1:6007` |
| Deterministic capture | `--fixed-fps 60 --write-movie out.avi --quit-after 600` |
| Profiling and timing | `--profiling`, `--gpu-profile`, `--benchmark`, `--print-fps` |
| Faster or quieter test runs | `--time-scale 4`, `--max-fps 30`, `--debug-mute-audio`, `--log-file out.log` |
| Force renderer or driver | `--rendering-method forward_plus/mobile/gl_compatibility`, `--rendering-driver vulkan/d3d12/metal/opengl3` |
| GDScript LSP/DAP for IDEs | `--lsp-port 6005`, `--dap-port 6006` (with `-e`) |
| Editor recovery | `--recovery-mode` |
| Godot 3 project conversion | `--convert-3to4` (dry run: `--validate-conversion-3to4`) |

**Engine flags go before `--`.** Everything after it is a user argument, so `-- --fixed-fps 60` is silently ignored and the run takes real time.

**`--headless` opens a 64×64 window.** `get_tree().root.size` is `(64, 64)` whatever the project settings say, so set `root.size` in a test that measures layout. A `CanvasItem` sees the stretched size only when a stretch mode is set.

Exit code 0 doesn't mean the run was clean: script errors only print. Read the output for `ERROR`.

Read user args (after `--`) with `OS.get_cmdline_user_args()`.
To quit from a `SceneTree` script, call `quit(exit_code)`. A `MainLoop` script returns `true` from `_process()`. Use `MainLoop` when autoloads must not run.
