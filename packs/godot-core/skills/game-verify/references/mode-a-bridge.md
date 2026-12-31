# Mode A: the command-file driver

`debug/boot.gd` starts the main scene paused. `debug/agent_bridge.gd` then runs your command files, and the game moves
only while a command advances it. There is no network port and no entry in `project.godot`, and it refuses to start in a
release build.

## Start it

```bash
dir=$(mktemp -d)
timeout -k 5 120 godot --headless --fixed-fps 60 --path game --script res://debug/boot.gd -- --agent-dir="$dir" &
```

- The agent folder must be an absolute path without an earlier run in it. Use a new one each time.
- Keep `--fixed-fps 60`, before the `--`. It gives one idle frame per tick, so runs repeat exactly.
- The driver waits for commands for as long as the process lives, so keep the `timeout`.

## Send commands

Write each file under a temporary name, then rename it. Files run in number order.

```bash
echo '{"cmd": "step", "args": [30]}' > "$dir/0001.jsonl.tmp" && mv "$dir/0001.jsonl.tmp" "$dir/0001.jsonl"
until [ -e "$dir/done/0001.jsonl" ]; do sleep 0.05; done
cat "$dir/trace.jsonl"
```

- One JSON object per line, with as many lines per file as you like. A failed command doesn't stop the ones after it.
- A file moves to `done/` once all its answers are in `trace.jsonl`.
- If the game crashes, the file never arrives in `done/`. Give the wait its own time limit.

| Command | Ticks | What it does |
| --- | --- | --- |
| `{"cmd": "step", "args": [30]}` | 30 | Lets the game run for that many physics ticks |
| `{"cmd": "action", "args": ["jump", "down"]}` | 1 | Presses an input action, or releases it with `"up"` |
| `{"cmd": "click", "args": ["Main/Shop/Buy"]}` | 2 | Left-clicks the middle of a Control, or a Node2D's position |
| `{"cmd": "waitfor", "args": ["Main/Hero:hp <= 0", 600]}` | 0 to 600 | Advances until the condition holds, and fails after the limit |
| `{"cmd": "trace", "args": [60, ["Main/Hero:position:x"]]}` | 60 | Records the fields on every tick |
| `{"cmd": "dump"}` | 0 | Lists every node: class, position, text, script variables |
| `{"cmd": "shot", "args": ["shop.png"]}` | 0 | Saves a picture in the agent folder. Fails with `--headless`. |
| `{"cmd": "quit"}` | 0 | Ends the game. The exit code is 1 if any command failed. |

Nothing else is accepted: there is no `eval`, and no way to call a method.

**Fields** are `<node path>:<property>`, optionally with a part, such as `Main/Hero:position:x`. Paths start below
`/root`, so autoloads work too: `Score:points`.

**Conditions** are `exists <node path>`, `missing <node path>`, or `<field> <op> <JSON value>`. The operators are
`== != < <= > >=`. Text needs quotes inside the string: `"Main/Label:text == \"Ready\""`.

**Clicks** fail when the node is hidden, disabled, outside the window or covered by something else. That is usually a
real fault in the interface.

## Read the answers

Each command adds one line to `trace.jsonl`:

```json
{"seq":1,"tick":30,"cmd":{"cmd":"step","args":[30.0]},"ok":true,"data":{"ticks":30}}
{"seq":2,"tick":90,"cmd":{"cmd":"waitfor","args":["Main/Hero:hp <= 0",60.0]},"ok":false,"error":"not met after 60 ticks, last value 5"}
```

`seq` is the file's number. `tick` counts the physics ticks the game has run, without the time spent waiting for you.

Also search Godot's own output for `ERROR:`. The driver reports its commands, not the game's errors.

## Pictures

`shot` needs a renderer, so start the same command inside `gamescope`, without `--headless`:

```bash
gamescope --backend headless -W 1280 -H 720 -w 1280 -h 720 -- \
  godot --display-driver x11 --audio-driver Dummy --fixed-fps 60 --path game --script res://debug/boot.gd -- --agent-dir="$dir"
```

`gamescope` hides Godot's exit code, so read `trace.jsonl` instead.
