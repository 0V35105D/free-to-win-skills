# Godot 4.8: performance

**Sections:** Tools · CPU: do less work · Threads · GPU and rendering · Loading and memory · Platform budgets (rule of thumb) · In-game perf HUD + custom monitor (shows in the editor's Monitors tab too) · MultiMesh crowd: 10k instances, one draw call, bulk buffer upload · Parallel work with WorkerThreadPool (results applied on the main thread) · Bullets without nodes (PhysicsServer2D query + RenderingServer canvas items)

**Measure first.** Never optimize blind. A budget of 16.6 ms per frame (60 FPS) or 8.3 ms (120 FPS) covers script, physics, rendering on the CPU and GPU.

## Tools
- Editor Debugger: **Profiler** (script functions; start it, play, then sort by self time), **Visual Profiler** (CPU vs GPU per render pass), **Monitors** (FPS, process/physics time, objects, nodes, **orphan nodes**, draw calls, video memory), Network Profiler, and **ObjectDB snapshots** (4.6+: diff two snapshots to find leaks).
- Code: `Performance.get_monitor(Performance.TIME_PROCESS)`, `RENDER_TOTAL_DRAW_CALLS_IN_FRAME`, `OBJECT_NODE_COUNT`, `OBJECT_ORPHAN_NODE_COUNT`. Add your own with `Performance.add_custom_monitor(&"game/enemies", callable)`.
- Native profilers (4.6+): Tracy, Perfetto (Android default) and Apple Instruments can see GDScript and GDExtension frames. Use them for frame-time spikes.
- CLI: `--profiling`, `--gpu-profile`, `--print-fps`, `--benchmark`. Use `--fixed-fps 60 --quit-after N` for repeatable runs.
- Leaks: orphan nodes are nodes removed from the tree but never freed. `Node.print_orphan_nodes()`, `get_orphan_node_ids()` (4.5+).

## CPU: do less work
- Disable processing you don't need: `set_process(false)`/`set_physics_process(false)` when idle. `VisibleOnScreenEnabler2D/3D` pauses off-screen actors. Timers beat per-frame polling.
- Per-frame code is the hot path. Cache nodes in `@onready`/`_Ready`. Use `StringName` literals (`&"jump"`) for actions, groups and method names. Don't call `get_tree().get_nodes_in_group()` every frame. Use typed GDScript (typed opcodes are faster).
- Signals and `call_group` are cheap for events, but don't emit them per entity per frame for thousands of entities.
- **Thousands of things:** stop using one Node per thing.
  - Visuals: `MultiMeshInstance3D/2D` (one draw call; write `multimesh.buffer` in bulk), or GPU particles.
  - Logic: plain arrays and structs in one manager script (data-oriented), not a script per entity.
  - Physics: `PhysicsServer2D/3D` bodies and areas without nodes, or one raycast batch per frame. In 4.8, `intersect_ray_into()` and the other `*_into` queries reuse a result object instead of allocating a Dictionary per call ([physics.md](physics.md)).
  - Rendering without nodes: `RenderingServer` instances and canvas items.
- Physics: keep `physics_ticks_per_second` at 60 unless the game needs more. Use simple primitive shapes, and avoid `ConcavePolygonShape3D` on moving bodies. Layers and masks cut pair checks. Let bodies sleep (`can_sleep`).

## Threads
- `WorkerThreadPool.add_task(callable)` / `add_group_task(callable, count)` (parallel for), then `wait_for_task_completion(id)`. That's better than raw `Thread` for most jobs.
- Scene-tree rule: nodes inside the tree may only be touched from the main thread, unless they're in a **thread group** (`process_thread_group = PROCESS_THREAD_GROUP_SUB_THREAD`, which processes that subtree in parallel and uses `call_deferred_thread_group` for cross-group calls). From worker threads, hand results back with `call_deferred` / `Callable.call_deferred()`. Assert with `Thread.is_main_thread()` (4.7).
- Shared data: guard it with `Mutex`, or give each worker its own slice and merge on the main thread.
- Background loading: `ResourceLoader.load_threaded_request(path, "", true)` uses sub-threads for dependencies.

## GPU and rendering
- Draw calls: merge static meshes and share materials, because each unique material on a mesh surface adds calls. Use MultiMesh for repeats and texture atlases in 2D.
- Lights and shadows are the usual GPU hogs. Use few shadowed omni and spot lights, keep `directional_shadow_max_distance` small, and bake static lighting (LightmapGI).
- Overdraw: big transparent particles and full-screen alpha. Use alpha scissor or hash for foliage and smaller particle quads.
- Scale detail: LOD (`mesh_lod_threshold`), `visibility_range_*`, occlusion culling, and resolution scaling (FSR, MetalFX) on weak GPUs. Pick the right renderer: Mobile or Compatibility for low-end (see [3d.md](3d.md)).
- Shader hitches: shader baker (export option), fewer material variants.

## Loading and memory
- `preload` loads at script load and blocks. Use it only for small things you always need. `load` is lazy. Threaded loading suits levels.
- `ResourceLoader` caches resources. Reuse them, and don't `duplicate()` shared resources unless you need per-instance state.
- Textures: VRAM-compressed import (default for 3D; enable for big 2D). Mipmaps for 3D. Limit max size per platform. Audio: Ogg streams for long tracks.
- VRAM-bound 3D scenes: texture streaming (4.8, experimental, Forward+/Mobile) keeps only the mip levels on screen in memory, within `rendering/textures/streaming/memory_budget_mb`. Watch `Performance.RENDER_STREAMING_TEXTURE_MEM_USED`. Setup is in [3d.md](3d.md).
- Free what you spawn: `queue_free()` and pools for bullets. Watch the orphan count stay flat.

## Platform budgets (rule of thumb)
Mobile: < 100–150 draw calls, 1 shadowed light, Mobile or Compatibility renderer, 30–60 FPS target. Web: Compatibility renderer, single-threaded unless the export uses threads (needs cross-origin isolation headers), and keep downloads small. Desktop or console: Forward+, profile on the minimum-spec hardware.

## In-game perf HUD + custom monitor (shows in the editor's Monitors tab too)
```gdscript
extends Label

var enemy_count := 0

func _ready() -> void:
	Performance.add_custom_monitor(&"game/enemies", func() -> int: return enemy_count)

func _exit_tree() -> void:
	if Performance.has_custom_monitor(&"game/enemies"):
		Performance.remove_custom_monitor(&"game/enemies")

func _process(_delta: float) -> void:
	text = "FPS %d | proc %.2f ms | phys %.2f ms | draws %d | nodes %d | orphans %d" % [
		Engine.get_frames_per_second(),
		Performance.get_monitor(Performance.TIME_PROCESS) * 1000.0,
		Performance.get_monitor(Performance.TIME_PHYSICS_PROCESS) * 1000.0,
		Performance.get_monitor(Performance.RENDER_TOTAL_DRAW_CALLS_IN_FRAME),
		Performance.get_monitor(Performance.OBJECT_NODE_COUNT),
		Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT),
	]
```

## MultiMesh crowd: 10k instances, one draw call, bulk buffer upload
```gdscript
extends MultiMeshInstance3D

@export var count := 10000
@export var area := 200.0

var _positions := PackedVector3Array()
var _velocities := PackedVector3Array()
var _buffer := PackedFloat32Array()

func _ready() -> void:
	multimesh = MultiMesh.new()
	multimesh.transform_format = MultiMesh.TRANSFORM_3D
	multimesh.mesh = BoxMesh.new()
	multimesh.instance_count = count
	_positions.resize(count)
	_velocities.resize(count)
	_buffer.resize(count * 12)  # 3x4 transform per instance
	for i in count:
		_positions[i] = Vector3(randf_range(-area, area), 0.0, randf_range(-area, area))
		_velocities[i] = Vector3(randf_range(-1, 1), 0.0, randf_range(-1, 1)).normalized() * 3.0

func _process(delta: float) -> void:
	for i in count:
		var p := _positions[i] + _velocities[i] * delta
		if absf(p.x) > area or absf(p.z) > area:
			_velocities[i] = -_velocities[i]
		_positions[i] = p
		var o := i * 12  # row-major basis (identity) + origin
		_buffer[o] = 1.0; _buffer[o + 1] = 0.0; _buffer[o + 2] = 0.0; _buffer[o + 3] = p.x
		_buffer[o + 4] = 0.0; _buffer[o + 5] = 1.0; _buffer[o + 6] = 0.0; _buffer[o + 7] = p.y
		_buffer[o + 8] = 0.0; _buffer[o + 9] = 0.0; _buffer[o + 10] = 1.0; _buffer[o + 11] = p.z
	multimesh.buffer = _buffer
```

## Parallel work with WorkerThreadPool (results applied on the main thread)
```gdscript
extends Node

var _heights := PackedFloat32Array()
var _noise := FastNoiseLite.new()
const SIZE := 512

func generate() -> void:
	_heights.resize(SIZE * SIZE)
	var task := WorkerThreadPool.add_group_task(_row, SIZE, -1, false, "terrain rows")
	WorkerThreadPool.wait_for_group_task_completion(task)  # or poll is_group_task_completed() per frame
	_apply.call_deferred()

func _row(y: int) -> void:  # runs on worker threads: no scene tree access here
	for x in SIZE:
		_heights[y * SIZE + x] = _noise.get_noise_2d(x, y)

func _apply() -> void:
	assert(Thread.is_main_thread())
	print("terrain ready: ", _heights.size())
```

## Bullets without nodes (PhysicsServer2D query + RenderingServer canvas items)
```gdscript
extends Node2D

const SPEED := 900.0

@export var bullet_texture: Texture2D

var _bullets: Array[Dictionary] = []

func fire(from: Vector2, dir: Vector2) -> void:
	var ci := RenderingServer.canvas_item_create()
	RenderingServer.canvas_item_set_parent(ci, get_canvas_item())
	RenderingServer.canvas_item_add_texture_rect(ci, Rect2(-4, -4, 8, 8), bullet_texture.get_rid())
	_bullets.append({"pos": from, "vel": dir.normalized() * SPEED, "ci": ci, "life": 2.0})

func _physics_process(delta: float) -> void:
	var space := get_world_2d().direct_space_state
	for i in range(_bullets.size() - 1, -1, -1):
		var b := _bullets[i]
		var next: Vector2 = b.pos + b.vel * delta
		var hit := space.intersect_ray(PhysicsRayQueryParameters2D.create(b.pos, next))
		b.life -= delta
		if hit or b.life <= 0.0:
			RenderingServer.free_rid(b.ci)
			_bullets.remove_at(i)
			continue
		b.pos = next
		RenderingServer.canvas_item_set_transform(b.ci, Transform2D(0.0, next))

func _exit_tree() -> void:
	for b in _bullets:
		RenderingServer.free_rid(b.ci)
```
