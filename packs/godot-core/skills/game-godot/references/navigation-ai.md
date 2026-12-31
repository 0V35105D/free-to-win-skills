# Godot 4.8: navigation-ai

**Sections:** Pick the tool · Navmesh setup and baking · Agent loop (the part people get wrong) · Direct queries (no agent) · AStarGrid2D essentials · AI architecture · Addons · 3D agent with avoidance (CharacterBody3D) · 2D agent (top-down) · Runtime navmesh rebake (procedural levels, opened doors) · Bake chunks through the server (parse on main thread, bake async) · Path query with costs and filters (no agent) · Grid pathfinding with AStarGrid2D (tactics, roguelike) · Enemy brain: enum states, timed decisions, perception · Hearing: a global noise event · Minimal behavior tree (no addon)

Navigation nodes and servers are still marked **experimental** in 4.8: the API works, but check names with `api_lookup.py` (e.g. `NavigationAgent3D`), never from memory. 2D has its own server since 4.5 (`NavigationServer2D`).

## Pick the tool
| Need | Use |
|---|---|
| Characters walking on free-form 2D/3D levels | `NavigationRegion2D/3D` (navmesh) + `NavigationAgent2D/3D` per unit |
| Square/hex-like grids: tactics, roguelikes, tower defense | `AStarGrid2D` (no navmesh, no baking) |
| Waypoint graphs, road networks, flying nodes, room graphs | `AStar3D`/`AStar2D` with your own points |
| Tile levels | `TileMapLayer` with navigation polygons on tiles (`navigation_enabled`) or bake a `NavigationRegion2D` over it |
| Jumps, ladders, teleports, doors between regions | `NavigationLink2D/3D` (start/end, `bidirectional`, costs) |
| Moving things others must avoid | `NavigationObstacle2D/3D` (`avoidance_enabled`; `affect_navigation_mesh`/`carve_navigation_mesh` for baking) |

## Navmesh setup and baking
- 3D: add `NavigationRegion3D` → new `NavigationMesh` → set `agent_radius`, `agent_height`, `agent_max_climb`, `agent_max_slope` to match your character → Bake. `cell_size`/`cell_height` must match the map (`navigation/3d/default_cell_size`) or you get edge-merge warnings.
- Source geometry: `geometry_parsed_geometry_type` = meshes, static colliders or both; `geometry_source_geometry_mode` = children of the region, or a group (`geometry_source_group_name`). Colliders are cheaper to parse than visual meshes.
- 2D: `NavigationRegion2D` → `NavigationPolygon`; draw an outline or bake from colliders/meshes; `agent_radius` shrinks it.
- Runtime rebake (doors, destructible walls, procedural levels): `region.bake_navigation_mesh()` (threaded by default; listen to `bake_finished`). For many chunks use `NavigationServer3D.parse_source_geometry_data()` on the main thread, then `bake_from_source_geometry_data_async()`. Parsing must happen on the main thread; baking can be threaded.
- Several regions merge when their edges overlap or are within `edge_connection_margin`. Use `navigation_layers` (bitmask) for unit types: e.g. layer 1 ground units, layer 2 large units, layer 3 swimmers.
- `enter_cost`/`travel_cost` on regions and links make paths prefer or avoid areas (roads cheap, swamp expensive).

## Agent loop (the part people get wrong)
1. Set `agent.target_position` when the goal changes (not every frame; each set re-queries the path).
2. Every physics frame: `if agent.is_navigation_finished(): return`, then `next := agent.get_next_path_position()` and steer toward it.
3. Without avoidance: set `velocity` and `move_and_slide()`. With avoidance: assign the desired velocity to `agent.velocity`, then move in the `velocity_computed(safe_velocity)` handler.
4. **The map is empty at first, and awaiting one physics frame is not enough.** Since 4.5 maps and regions sync on threads: on 4.8 the first path arrives 2 to 5 physics frames after the region enters the tree, and `map_get_iteration_id()` already reads 1 while every path is still empty. Pick one:
   - **Need a path now (tactics, tests, turn-based):** turn off `navigation/world/map_use_async_iterations` **and** `navigation/world/region_use_async_iterations` in the project settings, then call `NavigationServer3D.map_force_update(map)` after every change. With either flag on, `map_force_update()` returns and the path stays empty. To do it per map, call `map_set_use_async_iterations(map, false)` and `region_set_use_async_iterations(region.get_rid(), false)` for each region node; `map_get_regions()` is still empty before the first sync.
   - **Real-time game with the default async sync:** wait until the map answers for the place you care about, as `wait_for_navigation()` below does.
5. `velocity_computed` is emitted only while `avoidance_enabled` is true. With it off, code that moves the body in that handler stands still.
- `path_desired_distance`/`target_desired_distance`: raise them if agents orbit waypoints. `path_height_offset` (3D) fixes agents whose origin is far above the navmesh.
- Signals: `target_reached`, `navigation_finished`, `waypoint_reached`, `link_reached` (play a jump or climb animation, then continue).
- `is_target_reachable()` tells you when the final position isn't the target (blocked goal). `get_final_position()` is where the agent will stop.
- Avoidance (RVO) only steers velocities; it never changes the path. Tune `radius`, `neighbor_distance`, `max_neighbors`, `time_horizon_*`, `max_speed`, `avoidance_layers`/`avoidance_mask` and `avoidance_priority`. `use_3d_avoidance` only for flying units.
- Debug: Debug menu → Visible Navigation, and `agent.debug_enabled = true`.

## Direct queries (no agent)
- Paths: `NavigationServer3D.map_get_path(map, from, to, optimize, layers)`, or `query_path(NavigationPathQueryParameters3D, NavigationPathQueryResult3D)` for costs, region filters, `path_postprocessing` and simplification.
- Closest point: `map_get_closest_point(map, p)` snaps clicks and spawns to the navmesh. Random wander target: `map_get_random_point(map, layers, uniformly)`.
- Map RID: `get_world_3d().navigation_map` (3D), `get_world_2d().navigation_map` (2D).
- Thousands of units: skip agents, query paths for groups (flow-field or shared path to a leader) and use `AStarGrid2D` on a coarse grid. See [performance.md](performance.md).

## AStarGrid2D essentials
`region = Rect2i(...)`, `cell_size`, `diagonal_mode`, `default_compute_heuristic`, then **`update()`** before use (after changing region, size or cell shape). Then `set_point_solid(cell)`, `set_point_weight_scale(cell, cost)`, `fill_solid_region(rect)`. Paths: `get_id_path(from, to, allow_partial_path)` (cells) or `get_point_path` (positions). `allow_partial_path = true` returns the closest reachable path when the goal is blocked. **A solid start cell always returns an empty path, partial or not (4.6+):** when units mark their own cell solid, clear it before the query and set it again after. Not thread-safe: query from one thread.

## AI architecture
| Size of behavior | Use |
|---|---|
| 3–8 states (idle, patrol, chase, attack, flee) | enum state machine in the enemy script, or node states (see [architecture.md](architecture.md)) |
| Reusable, designer-tweaked, many enemy types | behavior tree: LimboAI or Beehave, or the small tree below |
| Many competing goals (needs, tactics, squad AI) | utility AI: score every action, pick the best, re-score on a timer |
- **Decide slowly, move every frame.** Run perception and decisions on a `Timer` (0.1–0.5 s, randomized per unit to spread load); keep steering in `_physics_process`.
- Perception: sight = distance check, then angle (`forward.dot(dir) > cos(half_fov)`), then one raycast for line of sight (cheapest first). Hearing = an autoload/global signal `noise_made(position, radius)` that nearby AIs check. Keep a `last_known_position` and search there after losing the target.
- Use groups (`get_tree().get_nodes_in_group(&"player")`) or an injected target. Don't hard-code node paths across scenes.
- Animation follows AI state; AI never waits on animation timing except through signals (`animation_finished`) or `AnimationTree` conditions.

## Addons
- **LimboAI** (1.9.x needs 4.8; 1.8.x for 4.6/4.7): behavior trees + hierarchical state machines with an editor, debugger and blackboard. It ships as a GDExtension or an engine module.
- **Beehave** (2.9.x, released for 4.7; test it on 4.8): behavior trees as nodes in the scene, pure GDScript, with a debug view.
Prefer plain code for small games; use an addon when designers edit trees or you have 10+ behaviors.

## 3D agent with avoidance (CharacterBody3D)
```gdscript
extends CharacterBody3D

@export var speed := 4.0
@export var turn_speed := 10.0

@onready var agent: NavigationAgent3D = $NavigationAgent3D

func _ready() -> void:
	agent.velocity_computed.connect(_on_velocity_computed)
	agent.link_reached.connect(_on_link_reached)
	await wait_for_navigation()

## Returns false when no navmesh answers within max_frames (missing, unbaked, or on another map).
func wait_for_navigation(max_frames := 60) -> bool:
	var map := agent.get_navigation_map()
	for _i in max_frames:
		if NavigationServer3D.map_get_iteration_id(map) > 0 \
				and NavigationServer3D.map_get_closest_point_owner(map, global_position).is_valid():
			return true
		await get_tree().physics_frame
	push_error("no navmesh under %s after %d frames" % [name, max_frames])
	return false

func go_to(target: Vector3) -> void:
	agent.target_position = target

func _physics_process(delta: float) -> void:
	if not is_on_floor():
		velocity += get_gravity() * delta
	if agent.is_navigation_finished():
		_apply_velocity(Vector3(0.0, velocity.y, 0.0))
		return
	var next := agent.get_next_path_position()
	var dir := global_position.direction_to(next)
	dir.y = 0.0
	var desired := dir.normalized() * speed
	if dir.length_squared() > 0.001:
		var look := Basis.looking_at(dir)
		basis = basis.slerp(look, clampf(turn_speed * delta, 0.0, 1.0)).orthonormalized()
	if agent.avoidance_enabled:
		agent.velocity = Vector3(desired.x, velocity.y, desired.z)  # result arrives in velocity_computed
	else:
		_apply_velocity(Vector3(desired.x, velocity.y, desired.z))

func _on_velocity_computed(safe_velocity: Vector3) -> void:
	_apply_velocity(safe_velocity)

func _apply_velocity(v: Vector3) -> void:
	velocity = v
	move_and_slide()

func _on_link_reached(details: Dictionary) -> void:
	# details has "owner" (the NavigationLink3D), "position", "link_entry_position", "link_exit_position".
	print("using link ", details.get("owner"))
```

## 2D agent (top-down)
```gdscript
extends CharacterBody2D

@export var speed := 160.0

@onready var agent: NavigationAgent2D = $NavigationAgent2D

func _ready() -> void:
	agent.velocity_computed.connect(func(v: Vector2) -> void:
		velocity = v
		move_and_slide())

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseButton and event.pressed and event.button_index == MOUSE_BUTTON_LEFT:
		# Snap the click to the navmesh so unreachable clicks still give a sensible goal.
		var map := get_world_2d().navigation_map
		agent.target_position = NavigationServer2D.map_get_closest_point(map, get_global_mouse_position())

func _physics_process(_delta: float) -> void:
	if agent.is_navigation_finished():
		return
	var desired := global_position.direction_to(agent.get_next_path_position()) * speed
	if agent.avoidance_enabled:
		agent.velocity = desired
	else:
		velocity = desired
		move_and_slide()
```

## Runtime navmesh rebake (procedural levels, opened doors)
```gdscript
extends NavigationRegion3D

## Rebakes after level geometry changes. Coalesces rapid requests into one bake.

var _pending := false

func _ready() -> void:
	bake_finished.connect(_on_bake_finished)

func request_rebake() -> void:
	if is_baking():
		_pending = true
		return
	bake_navigation_mesh(true)  # threaded: no frame hitch

func _on_bake_finished() -> void:
	if _pending:
		_pending = false
		bake_navigation_mesh(true)
```

## Bake chunks through the server (parse on main thread, bake async)
```gdscript
extends Node3D

@export var template: NavigationMesh

var _region_rid: RID

func _ready() -> void:
	_region_rid = NavigationServer3D.region_create()
	NavigationServer3D.region_set_map(_region_rid, get_world_3d().navigation_map)

func bake_chunk(chunk_root: Node3D) -> void:
	var nav_mesh: NavigationMesh = template.duplicate()
	var source := NavigationMeshSourceGeometryData3D.new()
	NavigationServer3D.parse_source_geometry_data(nav_mesh, source, chunk_root)
	NavigationServer3D.bake_from_source_geometry_data_async(nav_mesh, source,
			_on_baked.bind(nav_mesh))

func _on_baked(nav_mesh: NavigationMesh) -> void:
	NavigationServer3D.region_set_navigation_mesh(_region_rid, nav_mesh)

func _exit_tree() -> void:
	NavigationServer3D.free_rid(_region_rid)
```

## Path query with costs and filters (no agent)
```gdscript
extends Node3D

func find_path(from: Vector3, to: Vector3, layers := 1) -> PackedVector3Array:
	var params := NavigationPathQueryParameters3D.new()
	params.map = get_world_3d().navigation_map
	params.start_position = from
	params.target_position = to
	params.navigation_layers = layers
	params.simplify_path = true
	params.simplify_epsilon = 0.25
	var result := NavigationPathQueryResult3D.new()
	NavigationServer3D.query_path(params, result)
	return result.path

func random_wander_point(layers := 1) -> Vector3:
	return NavigationServer3D.map_get_random_point(get_world_3d().navigation_map, layers, true)
```

## Grid pathfinding with AStarGrid2D (tactics, roguelike)
```gdscript
extends Node2D

@export var walls: TileMapLayer
@export var swamp_cost := 3.0

var grid := AStarGrid2D.new()

func _ready() -> void:
	grid.region = walls.get_used_rect()
	grid.cell_size = Vector2(walls.tile_set.tile_size)
	grid.diagonal_mode = AStarGrid2D.DIAGONAL_MODE_ONLY_IF_NO_OBSTACLES
	grid.default_compute_heuristic = AStarGrid2D.HEURISTIC_OCTILE
	grid.default_estimate_heuristic = AStarGrid2D.HEURISTIC_OCTILE
	grid.update()  # required after region/cell_size changes, before any query
	for cell in walls.get_used_cells():
		var data := walls.get_cell_tile_data(cell)
		if data and data.get_custom_data("solid"):
			grid.set_point_solid(cell)
		elif data and data.get_custom_data("swamp"):
			grid.set_point_weight_scale(cell, swamp_cost)

func path_cells(from: Vector2i, to: Vector2i) -> Array[Vector2i]:
	if not grid.is_in_boundsv(from) or not grid.is_in_boundsv(to):
		return []
	return grid.get_id_path(from, to, true)  # partial path if the goal is blocked

func path_world(from_world: Vector2, to_world: Vector2) -> PackedVector2Array:
	var from := walls.local_to_map(walls.to_local(from_world))
	var to := walls.local_to_map(walls.to_local(to_world))
	var out := PackedVector2Array()
	for cell in path_cells(from, to):
		out.append(walls.to_global(walls.map_to_local(cell)))
	return out
```

## Enemy brain: enum states, timed decisions, perception
```gdscript
extends CharacterBody3D

enum State { PATROL, CHASE, SEARCH, ATTACK }

@export var patrol_points: Array[Marker3D] = []
@export var sight_range := 15.0
@export var fov_degrees := 110.0
@export var attack_range := 1.8
@export_flags_3d_physics var sight_mask := 1

var state := State.PATROL
var target: Node3D
var last_known_position := Vector3.ZERO
var _patrol_index := 0

@onready var agent: NavigationAgent3D = $NavigationAgent3D
@onready var think: Timer = $ThinkTimer

func _ready() -> void:
	think.wait_time = randf_range(0.15, 0.3)  # stagger AI updates across enemies
	think.timeout.connect(_think)
	think.start()

func _think() -> void:
	var player := get_tree().get_first_node_in_group(&"player") as Node3D
	var sees := player != null and can_see(player)
	if sees:
		target = player
		last_known_position = player.global_position
	match state:
		State.PATROL:
			if sees:
				_enter(State.CHASE)
			elif agent.is_navigation_finished() and not patrol_points.is_empty():
				_patrol_index = (_patrol_index + 1) % patrol_points.size()
				agent.target_position = patrol_points[_patrol_index].global_position
		State.CHASE:
			if not sees:
				_enter(State.SEARCH)
			elif global_position.distance_to(target.global_position) <= attack_range:
				_enter(State.ATTACK)
			else:
				agent.target_position = target.global_position
		State.SEARCH:
			if sees:
				_enter(State.CHASE)
			elif agent.is_navigation_finished():
				_enter(State.PATROL)
		State.ATTACK:
			if not sees or global_position.distance_to(target.global_position) > attack_range * 1.2:
				_enter(State.CHASE)

func _enter(next: State) -> void:
	state = next
	match next:
		State.SEARCH:
			agent.target_position = last_known_position
		State.ATTACK:
			agent.target_position = global_position

func can_see(other: Node3D) -> bool:
	var eye := global_position + Vector3.UP * 1.6
	var to_other := other.global_position + Vector3.UP - eye
	if to_other.length() > sight_range:
		return false  # cheapest check first
	var forward := -global_basis.z
	if forward.dot(to_other.normalized()) < cos(deg_to_rad(fov_degrees * 0.5)):
		return false
	var query := PhysicsRayQueryParameters3D.create(eye, eye + to_other, sight_mask, [get_rid()])
	var hit := get_world_3d().direct_space_state.intersect_ray(query)
	return hit.is_empty() or hit.collider == other

func _physics_process(delta: float) -> void:
	if not is_on_floor():
		velocity += get_gravity() * delta
	if agent.is_navigation_finished():
		velocity.x = 0.0
		velocity.z = 0.0
	else:
		var dir := global_position.direction_to(agent.get_next_path_position())
		var speed := 5.0 if state == State.CHASE else 2.5
		velocity.x = dir.x * speed
		velocity.z = dir.z * speed
	move_and_slide()
```

## Hearing: a global noise event
```gdscript
extends Node3D

## Listener component: put it on any AI. Emitters call NoiseListener3D.emit_noise(...).

signal heard(position: Vector3)

@export var hearing_multiplier := 1.0

func _ready() -> void:
	add_to_group(&"noise_listeners")

static func emit_noise(tree: SceneTree, origin: Vector3, radius: float) -> void:
	tree.call_group(&"noise_listeners", &"on_noise", origin, radius)

func on_noise(origin: Vector3, radius: float) -> void:
	if global_position.distance_to(origin) <= radius * hearing_multiplier:
		heard.emit(origin)
```

## Minimal behavior tree (no addon)
```gdscript
class_name BTNode
extends RefCounted

## Tiny behavior tree: composites and leaves return SUCCESS, FAILURE or RUNNING each tick.

enum Status { SUCCESS, FAILURE, RUNNING }

func tick(_actor: Node, _bb: Dictionary) -> Status:
	return Status.SUCCESS

class Sequence extends BTNode:
	var children: Array[BTNode]

	func _init(nodes: Array[BTNode]) -> void:
		children = nodes

	func tick(actor: Node, bb: Dictionary) -> Status:
		for child in children:
			var s := child.tick(actor, bb)
			if s != Status.SUCCESS:
				return s
		return Status.SUCCESS

class Selector extends BTNode:
	var children: Array[BTNode]

	func _init(nodes: Array[BTNode]) -> void:
		children = nodes

	func tick(actor: Node, bb: Dictionary) -> Status:
		for child in children:
			var s := child.tick(actor, bb)
			if s != Status.FAILURE:
				return s
		return Status.FAILURE

class Condition extends BTNode:
	var check: Callable

	func _init(predicate: Callable) -> void:
		check = predicate

	func tick(actor: Node, bb: Dictionary) -> Status:
		return Status.SUCCESS if check.call(actor, bb) else Status.FAILURE

class Action extends BTNode:
	var run: Callable

	func _init(callable: Callable) -> void:
		run = callable

	func tick(actor: Node, bb: Dictionary) -> Status:
		return run.call(actor, bb)
```
```gdscript
extends Node

## Builds a tree from BTNode and ticks it on a timer.

var root: BTNode
var blackboard := {}

func _ready() -> void:
	root = BTNode.Selector.new([
		BTNode.Sequence.new([
			BTNode.Condition.new(func(_a: Node, bb: Dictionary) -> bool: return bb.get("health", 100) < 25),
			BTNode.Action.new(_flee),
		]),
		BTNode.Sequence.new([
			BTNode.Condition.new(func(_a: Node, bb: Dictionary) -> bool: return bb.has("target")),
			BTNode.Action.new(_attack),
		]),
		BTNode.Action.new(_wander),
	])
	var t := Timer.new()
	t.wait_time = 0.2
	t.autostart = true
	t.timeout.connect(func() -> void: root.tick(get_parent(), blackboard))
	add_child(t)

func _flee(_actor: Node, _bb: Dictionary) -> BTNode.Status:
	return BTNode.Status.RUNNING

func _attack(_actor: Node, _bb: Dictionary) -> BTNode.Status:
	return BTNode.Status.SUCCESS

func _wander(_actor: Node, _bb: Dictionary) -> BTNode.Status:
	return BTNode.Status.RUNNING
```
