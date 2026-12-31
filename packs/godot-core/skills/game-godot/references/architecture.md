# Godot 4.8: architecture

**Sections:** Folder layout: by feature, not by file type · Composition rules · Autoloads (singletons): few and boring · Data: custom Resources · State machines · Scenes, loading, saving · Event bus autoload (register as "Events") · Enum state machine (small and fast) · Node-based state machine (many states with enter/exit) · Save system: versioned JSON in user:// (safe, no code execution) · Settings with ConfigFile · Scene manager with a threaded loading screen

Inspect what already exists before adding anything: `python scripts/project_inspect.py` (autoloads, input map, folders). Reuse existing systems rather than adding parallel ones.

## Folder layout: by feature, not by file type
```
res://
  game/                 # cross-cutting: autoloads, event bus, save system, settings
  common/               # reusable components (health, hitbox, interactable) + shared UI widgets
  player/  player.tscn  player.gd  player_stats.tres  sprites/  sfx/
  enemies/  goblin/ ...  enemy_base.tscn (inherited by each enemy)
  levels/  level_01.tscn ...
  ui/  hud/ menus/ theme/main_theme.tres
  addons/               # third-party plugins only
```
Use snake_case for files and folders (they're case-sensitive in exports). Keep each scene next to its script and assets.

## Composition rules
- **One scene per thing**, with a root node of the right type (`CharacterBody3D`, `Area2D`, `Control`). Instance scenes; don't build trees in code. Code only clones and drives them.
- Put reusable behavior in **component nodes** (`HealthComponent`, `Hitbox`, `Interactable`) with a `class_name`, typed signals and `@export` configuration. The parent wires them together.
- **Call down, signal up.** A node calls methods on its children and listens to their signals. It never reaches up with `get_parent().get_parent()`.
- Siblings talk through the common parent (signal → parent → method) or the event bus. Avoid hard `../../X` paths.
- Inject dependencies with `@export var target: Node3D` or `@export var stats: EnemyStats` set in the inspector. Use `%UniqueName` inside a scene.
- Groups (`add_to_group("enemies")`, `get_tree().call_group(...)`, `get_nodes_in_group`) are good for broadcast and queries. Don't use them to fetch one specific node.
- Scene inheritance (`enemy_base.tscn` → `goblin.tscn`) for variants. Composition for behaviors. Keep inheritance chains shallow, at most 2 levels.

## Autoloads (singletons): few and boring
Good uses: an `Events` signal bus, `SaveSystem`, `Settings`, `SceneManager`, `Audio`. Each owns global state and never holds level nodes.
Bad uses: a "GameManager" that knows every node. Gameplay state that belongs to a level goes in the level scene.
Register autoloads in Project Settings → Globals (stored as `[autoload] Name="*res://game/events.gd"`), or in `project.godot`.

## Data: custom Resources
- Write `class_name EnemyStats extends Resource` with `@export` fields, then create `.tres` files in the editor. Designers edit them in the inspector.
- Resources are **shared by default**. Every enemy using `goblin_stats.tres` sees the same object. Call `stats.duplicate()` per instance for mutable runtime state, or enable `resource_local_to_scene`.
- Use `duplicate_deep()` (4.5+) when nested sub-resources must be copied too.

## State machines
- A few states with simple logic: an `enum` plus `match` in `_physics_process` (code below).
- Many states, each with enter/exit/update: a node per state, or a `RefCounted` per state, driven by a small machine.
- Animation-only state: an `AnimationTree` StateMachine ([animation.md](animation.md)). Keep gameplay and animation state separate, and sync them through `travel()`.

## Scenes, loading, saving
- Switch scenes with `get_tree().change_scene_to_file(path)` / `change_scene_to_packed(ps)` / `change_scene_to_node(node)` (4.7). For large levels, load in the background with `ResourceLoader.load_threaded_request` behind a loading screen.
- Settings go in `ConfigFile` at `user://settings.cfg`. Saves go in JSON (`JSON.stringify`, and `JSON.new().parse()` to read) or `FileAccess.store_var(data, false)` at `user://save_1.json`.
- **Never `load()` `.tres`/`.res` files that users can edit or share as save files.** Resources can embed scripts, so this is arbitrary code execution. Use JSON or ConfigFile for anything that leaves the machine.
- Version every save file (`"version": 3`) and migrate on load.

## Event bus autoload (register as "Events")
```gdscript
extends Node
## Global signals only: no state, no logic. Emit: Events.coin_collected.emit(5)

signal coin_collected(amount: int)
signal enemy_killed(enemy_id: StringName, position: Vector3)
signal request_scene_change(path: String)
```

## Enum state machine (small and fast)
```gdscript
extends CharacterBody2D

enum State { IDLE, RUN, JUMP, FALL }

const SPEED := 220.0
const JUMP_VELOCITY := -420.0

var state := State.IDLE
var gravity: float = ProjectSettings.get_setting("physics/2d/default_gravity")

func _physics_process(delta: float) -> void:
	var dir := Input.get_axis("move_left", "move_right")
	match state:
		State.IDLE, State.RUN:
			velocity.x = dir * SPEED
			if Input.is_action_just_pressed("jump"):
				velocity.y = JUMP_VELOCITY
				_set_state(State.JUMP)
			elif not is_on_floor():
				_set_state(State.FALL)
			else:
				_set_state(State.RUN if dir != 0.0 else State.IDLE)
		State.JUMP, State.FALL:
			velocity.x = dir * SPEED
			velocity.y += gravity * delta
			if is_on_floor():
				_set_state(State.IDLE)
			elif velocity.y > 0.0:
				_set_state(State.FALL)
	move_and_slide()

func _set_state(next: State) -> void:
	if next == state:
		return
	state = next  # play animations / sounds on enter here
```

## Node-based state machine (many states with enter/exit)
```gdscript
class_name StateMachine
extends Node

signal state_changed(from: StringName, to: StringName)

@export var initial: MachineState

var current: MachineState

func _ready() -> void:
	for child in get_children():
		if child is MachineState:
			child.machine = self
	current = initial if initial else get_child(0) as MachineState
	current.enter()

func _physics_process(delta: float) -> void:
	current.physics_update(delta)

func transition(to_name: StringName) -> void:
	var next := get_node_or_null(NodePath(to_name)) as MachineState
	if next == null or next == current:
		return
	current.exit()
	state_changed.emit(current.name, next.name)
	current = next
	current.enter()
```
```gdscript
class_name MachineState
extends Node

var machine: StateMachine

func enter() -> void:
	pass

func exit() -> void:
	pass

func physics_update(_delta: float) -> void:
	pass
```

## Save system: versioned JSON in user:// (safe, no code execution)
```gdscript
extends Node

const SAVE_PATH := "user://save_%d.json"
const VERSION := 2

func save_game(slot: int, data: Dictionary) -> Error:
	data["version"] = VERSION
	var file := FileAccess.open(SAVE_PATH % slot, FileAccess.WRITE)
	if file == null:
		return FileAccess.get_open_error()
	file.store_string(JSON.stringify(data, "\t"))
	return OK

func load_game(slot: int) -> Dictionary:
	if not FileAccess.file_exists(SAVE_PATH % slot):
		return {}
	var json := JSON.new()  # parse() reports the line and lets you handle a damaged file
	if json.parse(FileAccess.get_file_as_string(SAVE_PATH % slot)) != OK or json.data is not Dictionary:
		push_warning("corrupt save slot %d, line %d: %s" % [slot, json.get_error_line(), json.get_error_message()])
		return {}
	return _migrate(json.data)

func _migrate(data: Dictionary) -> Dictionary:
	if int(data.get("version", 1)) < 2:
		data["coins"] = data.get("gold", 0)  # v1 called it gold
		data.erase("gold")
	data["version"] = VERSION
	return data
```

## Settings with ConfigFile
```gdscript
extends Node

const PATH := "user://settings.cfg"

var config := ConfigFile.new()

func _ready() -> void:
	config.load(PATH)  # missing file is fine: defaults below
	AudioServer.set_bus_volume_linear(AudioServer.get_bus_index(&"Master"), config.get_value("audio", "master", 0.8))
	get_window().mode = config.get_value("video", "window_mode", Window.MODE_WINDOWED)

func set_value(section: String, key: String, value: Variant) -> void:
	config.set_value(section, key, value)
	config.save(PATH)
```

## Scene manager with a threaded loading screen
```gdscript
extends CanvasLayer

signal progress(ratio: float)

var _path := ""

func change_scene(path: String) -> void:
	_path = path
	visible = true
	ResourceLoader.load_threaded_request(path, "PackedScene", true)
	set_process(true)

func _process(_delta: float) -> void:
	if _path.is_empty():
		set_process(false)
		return
	var ratio := []
	match ResourceLoader.load_threaded_get_status(_path, ratio):
		ResourceLoader.THREAD_LOAD_IN_PROGRESS:
			progress.emit(ratio[0])
		ResourceLoader.THREAD_LOAD_LOADED:
			get_tree().change_scene_to_packed(ResourceLoader.load_threaded_get(_path))
			_path = ""
			visible = false
		_:
			push_error("failed to load %s" % _path)
			_path = ""
			visible = false
```
