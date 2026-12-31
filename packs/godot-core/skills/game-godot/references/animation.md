# Godot 4.8: animation

**Sections:** AnimationPlayer · AnimationTree (use it for any character with more than ~3 states) · Root motion · Tween (code animation) · Skeletons, IK and constraints · Procedural animation tips · Drive an AnimationTree from a character (state machine + blend space + one-shot) · Root motion applied to a CharacterBody3D · Leg IK with TwoBoneIK3D (4.6+), set up from code · Tween recipes (pop-in, shake, sequence with tween_await, looping hover) · Building an Animation in code (method + value tracks)

Asset-side work (rigging, clips, root motion export) belongs in Blender. See the `blender-animation` and `blender-export-pipelines` skills if they're installed.

## AnimationPlayer
- Animations live in `AnimationLibrary` resources. The default library is `""`, so `play(&"run")` works, and other libraries are addressed as `&"lib/run"`. Imported GLB clips arrive as a library. Make a clip loop in the import settings (or with a `-loop` suffix) instead of editing the imported animation.
- `play(name, custom_blend, speed)`, `play_backwards`, `queue`, `seek(t, true)`, `speed_scale`. The `animation_finished(name)` signal lives on `AnimationMixer`. `play_with_capture` blends from the current pose.
- Tracks can set any property, call methods (`TYPE_METHOD`), play audio, run Bezier curves or start other animations. Use method tracks for footsteps and hit frames instead of timers.
- Interpolation per track: nearest, linear, cubic, and since 4.8 `INTERPOLATION_MAKIMA` (smooth like cubic but without overshoot between keys; `MAKIMA_ANGLE` for rotations).
- `clear_cache_on_stop = false` (4.8) keeps the track cache between plays, for animations that restart all the time.

## AnimationTree (use it for any character with more than ~3 states)
- Set `anim_player` and a `tree_root` (`AnimationNodeStateMachine` or `AnimationNodeBlendTree`). The AnimationPlayer becomes a clip container only, so don't call `play()` on it anymore.
- Drive it through parameters (`anim_tree.set("parameters/…", v)`, or `anim_tree["parameters/…"] = v` in GDScript):
  - State machine: `var pb: AnimationNodeStateMachinePlayback = tree["parameters/playback"]`, then `pb.travel(&"Jump")` (pathfinds through transitions), `pb.start(&"Idle")`, `pb.get_current_node()`.
  - Conditions on transitions: `parameters/conditions/is_grounded = true`. Advance expressions: set `advance_expression_base_node` and write expressions like `velocity.length() > 0.1`.
  - Blend space: `parameters/Locomotion/blend_position = Vector2(x, y)` (or a float for 1D).
  - One-shot: `parameters/Attack/request = AnimationNodeOneShot.ONE_SHOT_REQUEST_FIRE`. Transition node: `parameters/State/transition_request = "crouch"`.
- Blend spaces use `sync_mode` (4.7+: `SYNC_MODE_NONE`, `INDEPENDENT`, `CYCLIC_MUTABLE`, `CYCLIC_CONSTANT`) instead of the old `sync` bool. Cyclic modes keep walk and run feet in phase.
- **Signals from tree nodes (4.8, experimental):** assign an observer to the node's `observer` parameter, then connect to it: `tree.set("parameters/Attack/observer", AnimationNodeObserverOneShot.new())` gives `started`, `fade_in_finished`, `fade_out_started`, `finished`. `AnimationNodeObserverTransition` has `state_started`/`state_finished`, `AnimationNodeObserverBlendSpace` has `closest_point_changed`. The parameter is null until you set it (in the inspector or in code). No more polling `active` every frame.
- `callback_mode_process`: physics for gameplay-synced characters, idle for visuals. Use `MANUAL` + `advance(delta)` for deterministic or networked playback.

## Root motion
Set `root_motion_track` (for example `^"Armature/Skeleton3D:Root"`). Each physics frame, read `get_root_motion_position()` and `get_root_motion_rotation()`, then apply them to the CharacterBody (rotate them into world space) and call `move_and_slide()`. Code below.

## Tween (code animation)
- `create_tween()` on a node binds the tween to that node, which pauses and frees with it. Chain with `.set_trans(Tween.TRANS_CUBIC).set_ease(Tween.EASE_OUT)`. `tween_property(obj, "path:sub", final, dur).from(start).as_relative()`, `tween_callback(f)`, `tween_interval(t)`, `tween_method(f, a, b, dur)`, `parallel()`/`set_parallel()`, `set_loops(n)` and `chain()`.
- **`tween_await(signal)` (4.7)** holds the sequence until a signal fires. Add `.set_timeout(s)` when the signal might never come.
- Kill old tweens before starting new ones on the same property (`if t: t.kill()`), or they fight. Use `set_pause_mode(Tween.TWEEN_PAUSE_PROCESS)` for pause-menu animations and `set_process_mode(Tween.TWEEN_PROCESS_PHYSICS)` for physics objects.

## Skeletons, IK and constraints
- Everything that procedurally changes bones is a **`SkeletonModifier3D`** child of `Skeleton3D`. They run in tree order after animation, and each has `influence` and `active`.
- **IK framework (4.6+):** `TwoBoneIK3D` (arms and legs, needs a pole target), `FABRIK3D`, `CCDIK3D` and `JacobianIK3D` (chains), `SplineIK3D` (tails, spines along a Path3D). Settings are indexed lists (`set_setting_count(n)`, `set_root_bone_name(i, …)`, `set_target_node(i, path)`), so one node can solve several limbs. `SkeletonIK3D` is deprecated.
- Limits and helpers: `JointLimitationCone3D`, `BoneTwistDisperser3D`, `LimitAngularVelocityModifier3D` (4.6+).
- Constraints (4.5+): `LookAtModifier3D` (head tracking; 4.7 default `relative = false`), `AimModifier3D`, `CopyTransformModifier3D`, `ConvertTransformModifier3D`. Secondary motion: `SpringBoneSimulator3D` (hair, tails, cloth strips).
- `BoneAttachment3D` attaches weapons and props to a bone.
- Body-shape sliders (4.8): `Skeleton3D.set_bone_skin_scale(bone, scale)` thickens or lengthens the skin of one bone without scaling its children; add a `BoneSpaceAdjuster3D` so child bones follow the new length.
- 2D: `Skeleton2D` + `Bone2D` with `SkeletonModification2D*` stacks.

## Procedural animation tips
- Use frame-rate-independent smoothing, `x = lerp(x, target, 1.0 - exp(-speed * delta))`, instead of `lerp(x, target, 0.1)`.
- For squash and stretch, put the scale on a visual child node, never on the physics body.

## Drive an AnimationTree from a character (state machine + blend space + one-shot)
```gdscript
extends CharacterBody3D

signal attack_finished

@onready var anim_tree: AnimationTree = $AnimationTree
@onready var playback: AnimationNodeStateMachinePlayback = anim_tree["parameters/playback"]

func _ready() -> void:
	# 4.8 (experimental): an observer turns one-shot events into signals. The parameter is null until set.
	var observer := AnimationNodeObserverOneShot.new()
	anim_tree["parameters/Attack/observer"] = observer
	observer.finished.connect(attack_finished.emit)

func _physics_process(_delta: float) -> void:
	var local_vel := global_transform.basis.inverse() * velocity
	anim_tree["parameters/Locomotion/blend_position"] = Vector2(local_vel.x, -local_vel.z) / 6.0
	anim_tree["parameters/conditions/grounded"] = is_on_floor()
	anim_tree["parameters/conditions/airborne"] = not is_on_floor()
	if not is_on_floor() and playback.get_current_node() != &"Fall":
		playback.travel(&"Fall")

func attack() -> void:
	anim_tree["parameters/Attack/request"] = AnimationNodeOneShot.ONE_SHOT_REQUEST_FIRE

func is_attacking() -> bool:
	return anim_tree["parameters/Attack/active"]
```

## Root motion applied to a CharacterBody3D
```gdscript
extends CharacterBody3D

@onready var anim_tree: AnimationTree = $AnimationTree

func _ready() -> void:
	anim_tree.root_motion_track = ^"Armature/Skeleton3D:Root"
	anim_tree.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_PHYSICS

func _physics_process(delta: float) -> void:
	var motion := anim_tree.get_root_motion_position()
	quaternion = quaternion * anim_tree.get_root_motion_rotation()
	var horizontal := (global_basis * motion) / delta
	velocity.x = horizontal.x
	velocity.z = horizontal.z
	if not is_on_floor():
		velocity += get_gravity() * delta
	move_and_slide()
```

## Leg IK with TwoBoneIK3D (4.6+), set up from code
```gdscript
extends Skeleton3D

@export var left_foot_target: Node3D
@export var left_knee_pole: Node3D

func _ready() -> void:
	var ik := TwoBoneIK3D.new()
	ik.name = "LegIK"
	add_child(ik)
	ik.set_setting_count(1)
	ik.set_root_bone_name(0, "LeftUpLeg")
	ik.set_middle_bone_name(0, "LeftLeg")
	ik.set_end_bone_name(0, "LeftFoot")
	ik.set_target_node(0, ik.get_path_to(left_foot_target))
	ik.set_pole_node(0, ik.get_path_to(left_knee_pole))
	ik.influence = 1.0
```

## Tween recipes (pop-in, shake, sequence with tween_await, looping hover)
```gdscript
extends Node2D

signal door_opened

var _tween: Tween

func pop_in(node: CanvasItem) -> void:
	node.scale = Vector2.ZERO
	var t := node.create_tween().set_trans(Tween.TRANS_BACK).set_ease(Tween.EASE_OUT)
	t.tween_property(node, "scale", Vector2.ONE, 0.35)

func shake(node: Node2D, strength := 8.0, steps := 6) -> void:
	if _tween:
		_tween.kill()
	var origin := node.position
	_tween = create_tween()
	for i in steps:
		var falloff := 1.0 - float(i) / steps
		_tween.tween_property(node, "position", origin + Vector2(randf_range(-1, 1), randf_range(-1, 1)) * strength * falloff, 0.04)
	_tween.tween_property(node, "position", origin, 0.04)

func cutscene(actor: Node2D, door_pos: Vector2) -> void:
	var t := create_tween()
	t.tween_property(actor, "position", door_pos, 1.2)
	t.tween_callback(func() -> void: door_opened.emit())
	t.tween_await(door_opened).set_timeout(3.0)  # 4.7: wait for a signal inside the sequence
	t.tween_property(actor, "modulate:a", 0.0, 0.4)

func hover_forever(node: Node2D) -> void:
	var t := node.create_tween().set_loops().set_trans(Tween.TRANS_SINE)
	t.tween_property(node, "position:y", -6.0, 0.8).as_relative()
	t.tween_property(node, "position:y", 6.0, 0.8).as_relative()
```

## Building an Animation in code (method + value tracks)
```gdscript
extends AnimationPlayer

func _ready() -> void:
	var anim := Animation.new()
	anim.length = 1.0
	anim.loop_mode = Animation.LOOP_LINEAR
	var t := anim.add_track(Animation.TYPE_VALUE)
	anim.track_set_path(t, ^"Sprite2D:modulate")
	anim.track_set_interpolation_type(t, Animation.INTERPOLATION_MAKIMA)  # 4.8: smooth, no overshoot
	anim.track_insert_key(t, 0.0, Color.WHITE)
	anim.track_insert_key(t, 0.5, Color(1, 0.4, 0.4))
	anim.track_insert_key(t, 1.0, Color.WHITE)
	var m := anim.add_track(Animation.TYPE_METHOD)
	anim.track_set_path(m, ^".")
	anim.track_insert_key(m, 0.5, {"method": &"_on_pulse", "args": []})
	var lib := AnimationLibrary.new()
	lib.add_animation(&"pulse", anim)
	add_animation_library(&"fx", lib)
	play(&"fx/pulse")

func _on_pulse() -> void:
	print("pulse")
```
