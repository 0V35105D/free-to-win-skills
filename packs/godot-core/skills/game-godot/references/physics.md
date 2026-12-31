# Godot 4.8: physics

**Sections:** Choose the body · CharacterBody essentials · Layers and masks · Queries · Physics interpolation (smooth at any frame rate) · Ragdolls (3D) · Jolt specifics (default in new projects) · Fast objects · First-person controller (mouse look, gravity from Areas, pushing rigid bodies) · Raycast query (hitscan) and mouse picking · Allocation-free queries for hot paths (4.8) · Hitbox / hurtbox with Areas · Interact prompt with ShapeCast3D · Ragdoll on death (PhysicalBoneSimulator3D) · Teleport a body safely (interpolation-aware)

Check the engine first: `project_inspect.py` → `physics_3d`. **New 4.6+ projects use Jolt.** Older ones may still run GodotPhysics3D (`DEFAULT`). 2D always uses Godot's 2D engine.
Code that touches physics goes in `_physics_process` (fixed tick, `physics/common/physics_ticks_per_second`, default 60).

## Choose the body
| Body | Use for | You control |
|---|---|---|
| `CharacterBody2D/3D` | players, NPCs, anything with scripted movement | `velocity`, then `move_and_slide()` |
| `RigidBody2D/3D` | crates, debris, balls, physics props | forces and impulses (`apply_central_impulse`) or `_integrate_forces(state)` |
| `AnimatableBody2D/3D` | moving platforms, doors, elevators | position via AnimationPlayer or a tween (`sync_to_physics`) |
| `StaticBody2D/3D` | level geometry (`constant_linear_velocity` for conveyors) | nothing |
| `Area2D/3D` | triggers, hitboxes, pickups, gravity and wind zones | signals and overlap queries |
Never move a RigidBody by setting `position` each frame. Use forces, `freeze`, or `PhysicsServer3D.body_set_state` for teleports. `get_velocity_at_position(global_point)` (4.8) gives the speed of any point on a spinning body: use it for suspension, grip and impact damage.

## CharacterBody essentials
- Gravity: `velocity += get_gravity() * delta` reads Area overrides too. Then call `move_and_slide()`, which takes no arguments in 4.x.
- Floors: `up_direction`, `floor_max_angle`, `floor_snap_length` (raise it for stairs and ramps), `floor_stop_on_slope`, `floor_constant_speed`. Also `is_on_floor/wall/ceiling()` and `get_floor_normal()`.
- Moving platforms: `platform_on_leave` (keep or drop the platform's velocity). Riding works automatically on AnimatableBody and RigidBody.
- Collisions: loop `get_slide_collision_count()` → `get_slide_collision(i).get_collider()`, for example to push rigid bodies (code below).
- Stairs: Jolt and GodotPhysics have no automatic step-up. Use small ramps or a capsule plus snap, or a step-up raycast routine.
- Use a capsule collider for characters. Boxes snag on edges.

## Layers and masks
- **Layer** means "what I am". **Mask** means "what I scan for". Name the layers in Project Settings → Layer Names (`project_inspect.py` lists them).
- In code: `set_collision_layer_value(3, true)` and `set_collision_mask_value(2, false)` use 1-based layer numbers. Exports: `@export_flags_3d_physics var mask := 1`.
- A typical scheme: 1 world, 2 player, 3 enemies, 4 player hitbox, 5 enemy hurtbox, 6 pickups, 7 interactables. Projectiles only mask what they can hit.

## Queries
- Use `RayCast3D`/`ShapeCast3D` nodes for persistent checks (ground, line of sight, interaction). Call `force_raycast_update()` for an immediate result within the same frame.
- One-off checks: `get_world_3d().direct_space_state.intersect_ray(PhysicsRayQueryParameters3D.create(from, to, mask, [self_rid]))` returns a dictionary (`position`, `normal`, `collider`, `rid`, `face_index`), or empty on a miss. Run it only in `_physics_process`.
- Mouse picking in 3D: `camera.project_ray_origin(mouse)` and `project_ray_normal`, then the ray query above. Control nodes must not swallow the event first (`mouse_filter`).
- `intersect_shape`, `cast_motion` and `get_rest_info` work for area-of-effect and sweeps.
- **Hot paths (4.8):** `intersect_ray_into(query, result)` fills a reusable `PhysicsIntersectRayResult3D` and returns a bool, with no Dictionary per call. The same exists for `intersect_point`, `intersect_shape`, `cast_motion`, `collide_shape` and `get_rest_info`, in 2D and 3D. Keep the query and result objects as members (code below).

## Physics interpolation (smooth at any frame rate)
Turn on `physics/common/physics_interpolation`. Move and rotate physics-driven objects only in `_physics_process`. After a teleport, call `reset_physics_interpolation()`. Cameras that follow interpolated targets should follow in `_process`, or use `get_global_transform_interpolated()`.

## Ragdolls (3D)
Use Skeleton3D → `PhysicalBoneSimulator3D` (4.3+) → `PhysicalBone3D` children, created with the Skeleton3D menu "Create Physical Skeleton". Toggle with `physical_bones_start_simulation()`/`physical_bones_stop_simulation()`, and use `influence` to blend with animation. Active ragdolls should be driven by the simulator, not by moving the bones yourself.

## Jolt specifics (default in new projects)
- Better stacking, performance and determinism than GodotPhysics. `Area3D` reports overlaps with SoftBody3D (4.7) and static bodies.
- Unsupported joint parameters (bias, softness, relaxation and limit softness/restitution) print warnings. Single-body joints treat the body as `node_b` (setting `physics/jolt_physics_3d/joints/world_node`).
- `Generic6DOFJoint3D` (4.8, Jolt only): `set_angular_target_rotation(quat)` drives a joint toward a pose (powered ragdolls), limited by `angular_drive_x/torque_limit` and `linear_drive_x/force_limit`. These replace the deprecated `*_motor_*/force_limit`.
- `WorldBoundaryShape3D` has a limited effective size (`limits/world_boundary_shape_size`), and its `plane.d` sign flipped in 4.7. Prefer a big box for floors.
- Ray `face_index` needs `queries/enable_ray_cast_face_index`. Kinematic contacts need `simulation/generate_all_kinematic_contacts`, which costs performance.
- Tune limits for large worlds: `limits/max_bodies`, `max_body_pairs` and `max_contact_constraints`.

## Fast objects
Bullets and projectiles: use a raycast from the last to the current position each tick (hitscan), or `RigidBody3D.continuous_cd = true`. Thin walls plus fast bodies tunnel otherwise.

## First-person controller (mouse look, gravity from Areas, pushing rigid bodies)
```gdscript
extends CharacterBody3D

@export var speed := 5.0
@export var sprint_speed := 8.0
@export var jump_velocity := 4.5
@export var mouse_sensitivity := 0.002
@export var push_force := 1.5

@onready var head: Node3D = $Head

func _ready() -> void:
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		rotate_y(-event.relative.x * mouse_sensitivity)
		head.rotate_x(-event.relative.y * mouse_sensitivity)
		head.rotation.x = clampf(head.rotation.x, deg_to_rad(-89), deg_to_rad(89))
	elif event.is_action_pressed("ui_cancel"):
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE

func _physics_process(delta: float) -> void:
	if not is_on_floor():
		velocity += get_gravity() * delta
	elif Input.is_action_just_pressed("jump"):
		velocity.y = jump_velocity

	var input := Input.get_vector("move_left", "move_right", "move_up", "move_down")
	var dir := (transform.basis * Vector3(input.x, 0, input.y)).normalized()
	var target_speed := sprint_speed if Input.is_physical_key_pressed(KEY_SHIFT) else speed
	velocity.x = move_toward(velocity.x, dir.x * target_speed, target_speed * 10.0 * delta)
	velocity.z = move_toward(velocity.z, dir.z * target_speed, target_speed * 10.0 * delta)
	move_and_slide()

	for i in get_slide_collision_count():
		var c := get_slide_collision(i)
		var body := c.get_collider() as RigidBody3D
		if body:
			body.apply_central_impulse(-c.get_normal() * push_force)
```

## Raycast query (hitscan) and mouse picking
```gdscript
extends Node3D

@export_flags_3d_physics var hit_mask := 1 | 4

func hitscan(from: Vector3, to: Vector3, exclude: Array[RID] = []) -> Dictionary:
	var query := PhysicsRayQueryParameters3D.create(from, to, hit_mask, exclude)
	query.collide_with_areas = true
	return get_world_3d().direct_space_state.intersect_ray(query)

func pick_under_mouse(camera: Camera3D, max_distance := 1000.0) -> Node:
	var mouse := get_viewport().get_mouse_position()
	var origin := camera.project_ray_origin(mouse)
	var hit := hitscan(origin, origin + camera.project_ray_normal(mouse) * max_distance)
	return hit.get("collider") as Node
```

## Allocation-free queries for hot paths (4.8)
```gdscript
extends Node3D

## The *_into queries fill a reusable result object instead of building a Dictionary per call.
## Worth it for many queries per tick: bullets, sensors, AI line of sight. Call from _physics_process.

@export_flags_3d_physics var hit_mask := 1

var _ray := PhysicsRayQueryParameters3D.new()
var _hit := PhysicsIntersectRayResult3D.new()
var _sphere := SphereShape3D.new()
var _overlap := PhysicsShapeQueryParameters3D.new()
var _overlaps := PhysicsIntersectShapeResult3D.new()

func _ready() -> void:
	_ray.collision_mask = hit_mask
	_overlap.collision_mask = hit_mask
	_overlap.shape = _sphere
	_overlaps.max_intersections = 16

## Returns the node that was hit, or null. After a hit, read hit_position() and hit_normal().
func cast(from: Vector3, to: Vector3) -> Node3D:
	_ray.from = from
	_ray.to = to
	if get_world_3d().direct_space_state.intersect_ray_into(_ray, _hit):
		return _hit.collider as Node3D
	return null

func hit_position() -> Vector3:
	return _hit.position

func hit_normal() -> Vector3:
	return _hit.normal

func bodies_in_radius(center: Vector3, radius: float) -> Array[Node3D]:
	_sphere.radius = radius
	_overlap.transform = Transform3D(Basis.IDENTITY, center)
	var found: Array[Node3D] = []
	if get_world_3d().direct_space_state.intersect_shape_into(_overlap, _overlaps):
		for i in _overlaps.get_intersection_count():
			var body := _overlaps.get_collider(i) as Node3D
			if body:
				found.append(body)
	return found
```

## Hitbox / hurtbox with Areas
```gdscript
class_name Hurtbox
extends Area3D

signal hurt(amount: int, from: Node3D)

@export var invulnerable_time := 0.4

var _invulnerable := false

func _ready() -> void:
	area_entered.connect(_on_area_entered)

func _on_area_entered(area: Area3D) -> void:
	if _invulnerable or not area.has_meta(&"damage"):
		return
	hurt.emit(int(area.get_meta(&"damage")), area.owner as Node3D)
	_invulnerable = true
	await get_tree().create_timer(invulnerable_time, false, true).timeout
	_invulnerable = false
```

## Interact prompt with ShapeCast3D
```gdscript
extends ShapeCast3D

signal focus_changed(target: Node)

var focused: Node

func _physics_process(_delta: float) -> void:
	var best: Node = null
	for i in get_collision_count():
		var c := get_collider(i) as Node
		if c and c.has_method(&"interact"):
			best = c
			break
	if best != focused:
		focused = best
		focus_changed.emit(focused)

func try_interact(actor: Node) -> void:
	if focused and is_instance_valid(focused):
		focused.call(&"interact", actor)
```

## Ragdoll on death (PhysicalBoneSimulator3D)
```gdscript
extends Node3D

@onready var simulator: PhysicalBoneSimulator3D = $Armature/Skeleton3D/PhysicalBoneSimulator3D
@onready var anim: AnimationPlayer = $AnimationPlayer

func die(hit_impulse: Vector3, hit_bone: StringName) -> void:
	anim.stop()
	simulator.physical_bones_start_simulation()
	for bone in simulator.get_children():
		if bone is PhysicalBone3D and bone.bone_name == hit_bone:
			bone.apply_central_impulse(hit_impulse)
```

## Teleport a body safely (interpolation-aware)
```gdscript
extends CharacterBody3D

func teleport(to: Transform3D) -> void:
	global_transform = to
	velocity = Vector3.ZERO
	reset_physics_interpolation()  # no smeared frame between old and new position
```
