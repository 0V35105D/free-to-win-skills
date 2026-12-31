# Godot 4.8: typed GDScript

**Sections:** Script layout (official style guide order) · Typing rules (always typed: safer, and up to ~2x faster) · Signals and await · Language features you should use · Pitfalls (with fixes) · Typed component with signals, setter, exports and doc comments · Abstract base, variadic args, static members, typed collections (4.5+) · await, timers, tweens and safe coroutines · Signals: bind, one-shot, lambdas, autoload bus · match with guards and destructuring · Inner classes, enums and constants as data · Tool script with an inspector button (4.4+)

**Check after every edit:** `python scripts/gd_check.py [paths]` compiles every `.gd` file with the real engine and returns `{file, line, msg}` errors. Autoloads and `class_name`s resolve like they do at runtime. Look up any engine API with `scripts/api_lookup.py` before you use it.

## Script layout (official style guide order)
```
@tool / @icon / @abstract  →  class_name  →  extends  →  ## doc comment
signals → enums → constants → static vars → @export vars → vars → @onready vars
_static_init → _init → _enter_tree → _ready → _process/_physics_process → other virtuals
public methods → _private methods → inner classes
```
Use snake_case for files, functions and variables, PascalCase for classes and nodes, CONSTANT_CASE for constants and enum values. Indent with tabs. Prefix private members with `_`.

## Typing rules (always typed: safer, and up to ~2x faster)
- `var speed := 5.0` infers the type. Use `var target: Node3D` when there's no initializer. Use `: Variant` only on purpose.
- Typed containers: `Array[Enemy]`, `Dictionary[StringName, int]` (4.4+). Typed arrays reject wrong element types at runtime.
- Give every function a return type, including `-> void`. An override of a typed-return method must return on every path (4.7+).
- `node as Enemy` returns `null` when the cast fails, for objects. `is` tests the type. Use `is_instance_valid(x)` after any `await` that might outlive `x`.
- Enforce typing project-wide with `debug/gdscript/warnings/untyped_declaration = 2` (Error). Keep `inference_on_variant` at its default of Error.
- `int / int` is integer division. Write `float(a) / b` when you mean a fraction.

## Signals and await
- Declare typed signals: `signal health_changed(current: int, maximum: int)`. Emit with `health_changed.emit(hp, max_hp)`.
- Connect a Callable: `button.pressed.connect(_on_pressed)`. Add arguments with `.bind(id)` and one-shot behavior with `connect(f, CONNECT_ONE_SHOT)`. Avoid string forms like `connect("x", self, "y")`.
- Connections made in code don't need manual cleanup when either object is freed. Disconnect explicitly only when you'll reconnect, or when the source is a long-lived autoload and the target is a lambda capturing a freed node.
- `await sig` suspends the function. The caller gets control back immediately unless it also awaits. Any function containing `await` is a coroutine, so the caller must `await` it to get its return value.
- Prefer `await get_tree().create_timer(0.5).timeout` and `await get_tree().process_frame`/`physics_frame` to busy waits.
- "Call down, signal up": parents call methods on children, children emit signals. Cross-scene events go through an autoload event bus (see [architecture.md](architecture.md)).

## Language features you should use
- Properties: `var hp: int = 10:` followed by an indented `set(value): hp = clampi(value, 0, max_hp)`, or `set = _set_hp`.
- `@export` variants (check them with `api_lookup.py @export_range`): `@export_range(0, 100, 1, "or_greater")`, `@export_enum`, `@export_flags_3d_physics`, `@export_file("*.json")`, `@export_group("Movement")`, `@export_subgroup`, `@export_category`, `@export_storage`, `@export_custom`, `@export_tool_button("Bake", "Bake")` (4.4+).
- `@onready var label: Label = %ScoreLabel` uses a scene-unique name (`%`). That's safer than long `$A/B/C` paths. Type it with `: Label`, not `as Label`: a failed cast silently gives `null`, and 4.8 warns about it (`onready_with_cast`).
- `@abstract class_name Weapon` with `@abstract func fire() -> void` (4.5+). Variadic arguments: `func log_all(...parts: Array) -> void` (4.5+).
- Lambdas: `var double := func(x: int) -> int: return x * 2`. They capture locals **by value**. Mutate shared state through an Array or Dictionary, or through a member variable.
- `match` handles literals, `[a, b, ..]`, `{"k": v}`, `var x` bindings and `when` guards (4.3+).
- `static var`/`static func`, `const PRELOADED := preload("res://x.tscn")`, `&"string_name"`, `^"Node/Path"`.
- Doc comments: `##` above members (shown in the editor's help and by `--gdscript-docs`). 4.8 adds callouts: `## [note]Text[/note]`, also `[warning]`, `[tip]`, `[important]`.

## Pitfalls (with fixes)
| Symptom | Cause, then fix |
|---|---|
| `Invalid access ... on a base object of type 'null instance'` | Wrong node path, or used before `_ready`. Use `@onready`/`%Unique`, and `get_node_or_null` when a node is optional. |
| `previously freed` | An await or deferred call outlived the node. Check `is_instance_valid()` or `is_inside_tree()`. |
| Physics or tree changes during a callback error out | Use `call_deferred("add_child", n)`, `set_deferred("disabled", true)` or `queue_free()`. |
| `Cyclic reference` / `Could not resolve class` | `class_name` cycles between preloads. Use type hints with `load()` at runtime, or split the shared type into its own script. |
| A signal callback never fires | Connected in `_ready` of a node that isn't in the tree yet, signature mismatch, or a typo in the signal name. Typed `sig.connect()` catches typos at parse time. |
| Exported var resets | Value set in `_init` gets overwritten by the scene file. Initialize in the declaration or in `_ready`. |
| Mixed tabs and spaces | Tabs only. Godot rejects mixed indentation. |
| `standalone expression` warning on a `"""..."""` block (4.8) | A triple-quoted string is a real string, not a comment: it ships in the export and runs. Use `#` or `##`. |
| `Could not find base class` for an inner class (4.8) | A script can't extend its own inner class. Move the base to its own file, or `extends "res://base.gd"`. |

## Typed component with signals, setter, exports and doc comments
```gdscript
class_name Stamina
extends Node
## Regenerating resource. Emits [signal changed] on every change.

signal changed(current: float, maximum: float)
signal depleted

@export_range(1.0, 500.0, 1.0, "or_greater") var maximum := 100.0
@export var regen_per_second := 15.0
@export_group("Advanced")
@export var regen_delay := 0.75

var current: float = maximum:
	set(value):
		var clamped := clampf(value, 0.0, maximum)
		if is_equal_approx(clamped, current):
			return
		current = clamped
		changed.emit(current, maximum)
		if current == 0.0:
			depleted.emit()

var _cooldown := 0.0

func _physics_process(delta: float) -> void:
	if _cooldown > 0.0:
		_cooldown -= delta
	else:
		current += regen_per_second * delta

## Returns false (and spends nothing) when there is not enough stamina.
func try_spend(amount: float) -> bool:
	if amount > current:
		return false
	current -= amount
	_cooldown = regen_delay
	return true
```

## Abstract base, variadic args, static members, typed collections (4.5+)
```gdscript
@abstract
class_name Weapon
extends Node3D

static var shots_fired_total := 0

@export var damage := 10
var _hits: Dictionary[StringName, int] = {}

@abstract func _fire_projectile(direction: Vector3) -> void

func fire(direction: Vector3) -> void:
	shots_fired_total += 1
	_fire_projectile(direction.normalized())

func register_hit(target: StringName) -> void:
	_hits[target] = _hits.get(target, 0) + 1

static func describe(...parts: Array) -> String:
	return " | ".join(parts.map(func(p: Variant) -> String: return str(p)))
```

## await, timers, tweens and safe coroutines
```gdscript
extends Node2D

signal intro_finished

@onready var _sprite: Sprite2D = $Sprite2D

func play_intro() -> void:
	var tween := create_tween().set_trans(Tween.TRANS_QUAD).set_ease(Tween.EASE_OUT)
	tween.tween_property(_sprite, "modulate:a", 1.0, 0.4).from(0.0)
	tween.parallel().tween_property(_sprite, "scale", Vector2.ONE, 0.4).from(Vector2(0.6, 0.6))
	await tween.finished
	await get_tree().create_timer(0.25).timeout
	if not is_inside_tree():  # the node may have been freed or removed meanwhile
		return
	intro_finished.emit()

func load_level_async(path: String) -> PackedScene:
	ResourceLoader.load_threaded_request(path)
	while ResourceLoader.load_threaded_get_status(path) == ResourceLoader.THREAD_LOAD_IN_PROGRESS:
		await get_tree().process_frame
	return ResourceLoader.load_threaded_get(path) as PackedScene
```

## Signals: bind, one-shot, lambdas, autoload bus
```gdscript
extends Control

@onready var _grid: GridContainer = %Grid

func _ready() -> void:
	for i in 9:
		var b := Button.new()
		b.text = str(i + 1)
		b.pressed.connect(_on_slot_pressed.bind(i))
		_grid.add_child(b)
	Events.player_died.connect(_on_player_died, CONNECT_ONE_SHOT)
	Events.score_changed.connect(func(new_score: int) -> void: print("score ", new_score))

func _on_slot_pressed(index: int) -> void:
	print("slot ", index)

func _on_player_died() -> void:
	get_tree().reload_current_scene.call_deferred()
```

## match with guards and destructuring
```gdscript
extends RefCounted

func classify(value: Variant) -> String:
	match value:
		0:
			return "zero"
		var n when n is int and n < 0:
			return "negative"
		[var x, var y]:
			return "pair %s,%s" % [x, y]
		{"type": "enemy", "hp": var hp}:
			return "enemy with %d hp" % hp
		_:
			return "other"
```

## Inner classes, enums and constants as data
```gdscript
extends Node

enum State { IDLE, RUN, JUMP }

const SPEEDS: Dictionary[State, float] = {State.IDLE: 0.0, State.RUN: 6.0, State.JUMP: 4.0}

var state := State.IDLE

class Snapshot:
	var position: Vector3
	var state: int

	func _init(p_position: Vector3, p_state: int) -> void:
		position = p_position
		state = p_state

func snapshot(at: Vector3) -> Snapshot:
	return Snapshot.new(at, state)
```

## Tool script with an inspector button (4.4+)
```gdscript
@tool
extends Node3D

@export_tool_button("Scatter", "Add") var scatter_action := _scatter
@export var count := 10

func _scatter() -> void:
	for child in get_children():
		child.queue_free()
	for i in count:
		var marker := Marker3D.new()
		marker.position = Vector3(randf_range(-5, 5), 0, randf_range(-5, 5))
		add_child(marker)
		marker.owner = get_tree().edited_scene_root  # makes it saved with the scene
```
