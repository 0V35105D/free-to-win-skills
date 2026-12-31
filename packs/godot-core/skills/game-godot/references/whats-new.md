# Godot 4.8: what changed

**Sections:** 4.8 (current, Dec 2026; patch releases have no compatibility breaks) · 4.7 (4.7.2, Aug 2026) · 4.6 · 4.5 · Syntax (GDScript) · Nodes and classes · Members and APIs · 4.x changes old 4.x code still trips on

Sources: diffs of the engine API between 4.4, 4.5, 4.7.2 and 4.8, the official release notes and the migration guides. Check exact signatures with `api_lookup.py`.

## 4.8 (current, Dec 2026; patch releases have no compatibility breaks)
**Use**
- `Trail3D`: sword slashes, tire tracks, projectile trails in every renderer (`lifetime` or `max_length`, `width_curve`, `color_gradient`, billboard mode). See [shaders-vfx.md](shaders-vfx.md).
- **Theme sounds:** Controls play sounds from theme items (`pressed_sound`, `hover_sound`, `focus_sound`…) on the bus `audio/buses/gui_theme_bus`. Override per node with `add_theme_sound_override()`. See [ui.md](ui.md).
- Text that fits its box: `Label`/`RichTextLabel.resize_font_to_fit` with `minimum_font_size`/`maximum_font_size`. `SpinBox.format` (`"%d px"`), `TabBar.tab_sizing`, `BoxContainer.reverse_sort`, sticky `Tree` rows.
- `FuzzySearch` (experimental): `search(query, target)` and `search_all(query, targets)` return scored `FuzzySearchMatch` objects.
- Physics queries without allocations: `PhysicsDirectSpaceState3D.intersect_ray_into(params, result)` and the other `*_into` methods fill reusable result objects. `RigidBody2D/3D.get_velocity_at_position()`.
- Rendering: screen-space contact shadows for directional lights and multi-bounce AO (Forward+), texture mip streaming (Forward+/Mobile, experimental), `LightmapGI.specular_intensity`, **decals in the Compatibility renderer** (so on Web too), ASTC 6×6 and `Image.CompressProfile`, the import option `mipmaps/preserve_alpha_test_coverage` for foliage.
- Animation: `Animation.INTERPOLATION_MAKIMA` (smooth, no overshoot), `AnimationNodeObserver` objects that emit signals for AnimationTree one-shots, transitions and blend spaces (experimental), `BoneSpaceAdjuster3D` with `Skeleton3D.set_bone_skin_scale()`.
- Input: gamepad touchpads (`Input.get_joy_touchpad_fingers()`), `InputEventScreenTouch.long_press`, `Input.get_device_orientation()`, gyro auto-calibration, a built-in fullscreen toggle (Alt+Enter, action `ui_toggle_fullscreen`).
- `HTTPRequest.keep_partial_download` + `append_to_download_file` resume downloads. `DisplayServer.send_toast_notification()` (Windows). `ResourceLoader.get_resource_type(path)`, `OS.get_preferred_locales()`, `BaseButton.press()`, `Vector2.inverse()`.
- GDScript: `[note]`, `[warning]`, `[tip]`, `[important]` tags in doc comments; wavy underlines for errors; experimental symbol rename.
- Shaders: `bool` converts implicitly to `float`/`int`/`uint` constants; VisualShader node groups; `Shader.set_include_path()`.
- Editor: main screens are docks (`EditorDock.DOCK_SLOT_MAIN_SCREEN`), Project → Setup Android Build… installs the Android and Java SDKs, AAR export, a macOS architecture selector, a filter for export options, `Object` values written one property per line in `.tscn`/`.tres` (smaller diffs), an upgrade prompt for older projects in the Project Manager.

**Breaking / behavior**
- `Node3D._enter_world`/`_exit_world` are gone: handle `NOTIFICATION_ENTER_WORLD`/`NOTIFICATION_EXIT_WORLD`.
- `Image.compress()`/`compress_from_channels()` take a `CompressProfile` where the ASTC format was.
- `ClassDB.can_instantiate()` is false for script global classes: look them up in `ProjectSettings.get_global_class_list()`.
- GDScript: a script can't extend its own inner class. A triple-quoted string used as a comment now raises the `standalone_expression` warning. `@onready var x := $Node as Type` raises `onready_with_cast`.
- New-project defaults only: focus navigation strategy Balloon (`gui/common/auto_focus_strategy`), gamepad input ignored while the window is unfocused, multi-bounce AO on. Existing projects keep their values.
- Alt+Enter toggles fullscreen by default: drop your own toggle or turn off `display/window/size/enable_toggle_fullscreen_shortcut`.
- Gamepad gyro calibrates itself: `Input.set_joy_motion_sensors_auto_calibration_enabled(device, false)` to opt out.
- Compositor effects see resolved depth after the transparent pass only when `access_resolved_depth` is true.
- Editor plugins: `_has_main_screen`, `_get_plugin_icon`, `EditorInterface.get_editor_main_screen()` and `set_main_screen_editor()` are deprecated; `ScriptEditor` is an `EditorDock`. `EditorContextMenuPlugin._popup_menu` → `_get_menu_options`.
- Deprecated: `SpinBox.prefix`/`suffix` (use `format`), `Generic6DOFJoint3D` `*_motor_*/force_limit` (use `angular_drive_*/torque_limit` and `linear_drive_*/force_limit`), the Android long-press-as-right-click setting.
- GDExtension classes can't register a member that shadows a superclass member.
- Android Gradle project layout changed: `GodotApp.java` and `res` moved under `res://android/build/dataLib/src/main/`.
- One main thread only (LibGodot embedders).

## 4.7 (4.7.2, Aug 2026)
**Use**
- `AreaLight3D`: a rectangular area light (`area_size`, `area_texture`, `area_normalize_energy`) for screens, windows and neon tubes. Shadows use PCSS. Mobile has an approximate penumbra and Compatibility has no area-light shadows. It costs more GPU time than omni and spot lights.
- HDR output on Windows, macOS, iOS, visionOS and Linux Wayland: `Window.hdr_output_requested`, `DisplayServer.window_is_hdr_output_supported()`.
- `Tween.tween_await(signal)`: pauses a tween until the signal fires. `AwaitTweener.set_timeout()` adds a timeout.
- `VirtualJoystick`: a built-in touch joystick (Fixed, Dynamic and Following modes).
- Gamepad motion sensors: `Input.set_joy_motion_sensors_enabled()`, `get_joy_gyroscope()`, `get_joy_accelerometer()`, `get_joy_gravity()`. Also `has_joy_light()`/`set_joy_light()`, plus vibration queries.
- `Control.offset_transform_*`: a visual transform (position, rotation, scale, pivot) that containers don't overwrite. It's handy for juicy UI animation.
- `SceneTree.change_scene_to_node(node)`; `Thread.is_main_thread()`.
- `PopupMenu`/`OptionButton` search bar; `RichTextLabel` `[img height=1em]` sizing; conic gradients (`GradientTexture2D.FILL_CONIC`).
- 3D particle scale and rotation: `ParticleProcessMaterial.use_scale_3d`, `use_rotation_3d`.
- `CSGShape3D.autosmooth`/`smoothing_angle`; `Window.set_taskbar_progress_*`; Android picture-in-picture (`DisplayServer.pip_mode_*`).
- `AccessibilityServer` (accessibility moved out of `DisplayServer`); `GodotInstance` (LibGodot embedding).
- Editor: the Asset Store replaces the Asset Library, there's an export template downloader per platform, a MeshLibrary editor and inline shader previews.

**Breaking / behavior**
- New projects default to stretch mode `canvas_items` and aspect `expand`.
- `AnimationNodeBlendSpace1D/2D.sync` became `sync_mode` (enum).
- GDScript: an override of a typed-return method must return explicitly. Setting one element of a packed array no longer calls the property setter.
- `InputEvent.device` is `DEVICE_ID_KEYBOARD`/`DEVICE_ID_MOUSE` for keyboard and mouse.
- Jolt: `WorldBoundaryShape3D.plane.d` sign is flipped. SoftBody3D mass defaults to 1 kg total. `Area3D` now reports SoftBody3D overlaps.
- `AudioStreamPlayer2D/3D.area_mask` default is now 0. `LookAtModifier3D.relative` default is now false.
- CanvasItem line drawing lost its antialiasing feather, so lines look thinner.
- macOS 11+ is required. `AudioEffectSpectrumAnalyzer.tap_back_pos` was removed.

## 4.6
**Use**
- **Jolt is the default 3D physics engine for new projects.** Existing projects keep their setting (`physics/3d/physics_engine`).
- New IK framework on `SkeletonModifier3D`: `IKModifier3D` with `TwoBoneIK3D`, `FABRIK3D`, `CCDIK3D`, `SplineIK3D`, `JacobianIK3D`, plus `JointLimitationCone3D`, `BoneTwistDisperser3D` and `LimitAngularVelocityModifier3D`.
- `Control.pivot_offset_ratio` (a 0–1 pivot). Mouse focus and keyboard focus are separate (`grab_focus(hide_focus)`).
- SSR overhaul; glow blends before tonemapping (default blend mode is Screen); `Environment.tonemap_agx_white`/`tonemap_agx_contrast`; octahedral reflection probes.
- Unique node IDs in scenes; delta-encoded patch PCKs (`--export-patch`); Direct3D 12 is the default on Windows for new projects (existing ones keep `rendering/rendering_device/driver.windows`).
- Tracy, Perfetto and Instruments profiling for GDScript and GDExtension.
- `StreamPeerUDS`/`UDSServer` (Unix domain sockets).
- Editor: the Modern theme, floating docks and a select-only mode. `EditorDock` lets plugins create docks.

**Breaking / behavior**
- `MeshInstance3D.skeleton` default changed to `NodePath("")`.
- Glow defaults changed, and volumetric fog looks brighter.
- `StreamPeerTCP`/`TCPServer` methods moved to `StreamPeerSocket`/`SocketServer`.
- `FileAccess.get_as_text(skip_cr)` lost its argument.
- Re-save scenes through **Project > Tools > Upgrade Project Files** to avoid large VCS diffs.

## 4.5
**Use**
- GDScript `@abstract` classes and methods; variadic functions `func f(...args: Array)`.
- Script backtraces (`Engine.capture_script_backtraces()`, `ScriptBacktrace`). Custom `Logger` subclasses via `OS.add_logger()` for in-game bug reports.
- `duplicate_deep()` on `Array`, `Dictionary` and `Resource`. Plain `duplicate(true)` no longer copies external sub-resources.
- `ResourceUID.path_to_uid()`/`uid_to_path()`.
- Stencil buffer on `BaseMaterial3D` (`stencil_mode`, outline and x-ray presets); bent normals; specular occlusion; SMAA.
- Shader baker (export option) pre-compiles shaders for much faster first loads.
- Screen readers via AccessKit (`Control.accessibility_*`, experimental). `FoldableContainer`.
- `Control.focus_behavior_recursive`/`mouse_behavior_recursive` disable input for a whole subtree.
- TileMapLayer physics chunking (`physics_quadrant_size`, default 16 cells per body).
- Bone constraints: `AimModifier3D`, `CopyTransformModifier3D`, `ConvertTransformModifier3D`.
- SDL3 gamepad driver; a separate 2D navigation server; `Input.is_action_just_pressed_by_event()`.
- `SceneTree.scene_changed` signal; `Node.get_orphan_node_ids()`.

**Breaking / behavior**
- `Node.get_rpc_config` was renamed `get_node_rpc_config`.
- `TileMapLayer.get_coords_for_body_rid()` behaves differently because of chunking. Set `physics_quadrant_size = 1` to get the old behavior.
- Navigation region updates are asynchronous by default.

# Old APIs and their 4.8 replacements

Every name on the right exists in 4.8. Confirm anything not listed here with `api_lookup.py`.

## Syntax (GDScript)
| Old | 4.8 |
|---|---|
| `export var x = 1`, `onready var`, `tool` | `@export var x := 1`, `@onready var`, `@tool` |
| `setget set_x, get_x` | `var x: int: set = set_x, get = get_x` or an inline `set(v):` block |
| `yield(obj, "sig")`, `yield(get_tree().create_timer(1), "timeout")` | `await obj.sig`, `await get_tree().create_timer(1.0).timeout` |
| `connect("sig", obj, "method", [binds])` | `sig.connect(obj.method.bind(...))` |
| `emit_signal("sig", a)` | `sig.emit(a)` (`emit_signal` still exists but is untyped) |
| `funcref(obj, "m")` | `obj.m` (a `Callable`), or `Callable(obj, "m")` |
| `remote`/`master`/`puppet` keywords | `@rpc("any_peer", "call_local", "reliable")` |
| `PoolStringArray` and others | `PackedStringArray`, `PackedVector3Array`, … |
| `.empty()` | `.is_empty()` |
| `instance()` | `instantiate()` |
| `deg2rad`, `rand_range`, `stepify`, `range_lerp` | `deg_to_rad`, `randf_range`, `snapped`, `remap` |
| `str2var`, `to_json`, `parse_json` | `str_to_var`, `JSON.stringify`, `JSON.new().parse(text)` |
| `Array.invert()`, `find_last` | `reverse()`, `rfind` |
| Untyped dictionaries only | Typed `Dictionary[String, int]` (4.4+) |
| `Engine.editor_hint` | `Engine.is_editor_hint()` |

## Nodes and classes
| Old | 4.8 |
|---|---|
| `KinematicBody(2D)` + `move_and_slide(vel, up)` | `CharacterBody3D/2D`: set `velocity` and `up_direction`, then call `move_and_slide()` with no arguments |
| `Spatial`, `Position3D/2D`, `Listener` | `Node3D`, `Marker3D/2D`, `AudioListener3D` |
| `Sprite`, `AnimatedSprite`, `Light2D` | `Sprite2D`, `AnimatedSprite2D`, `PointLight2D` |
| `MeshInstance`, `Camera`, `RayCast`, `Particles` | add a `3D` suffix: `MeshInstance3D`, `Camera3D`, `RayCast3D`, `GPUParticles3D` |
| `TileMap` (deprecated) | one `TileMapLayer` node per layer |
| `ParallaxBackground`/`ParallaxLayer` (deprecated) | `Parallax2D` |
| `YSort` | `y_sort_enabled` on any `CanvasItem` |
| `Tween` node | `create_tween()` (a RefCounted that starts on its own) |
| `ViewportContainer` + `Viewport` | `SubViewportContainer` + `SubViewport` |
| `GIProbe`, `BakedLightmap` | `VoxelGI`, `LightmapGI` (or SDFGI on the Environment) |
| `VisibilityNotifier` | `VisibleOnScreenNotifier3D/2D` |
| `ImmediateGeometry` | `ImmediateMesh` |
| `Navigation` node | `NavigationRegion3D` + `NavigationAgent3D` (+ `NavigationServer3D`) |
| `SkeletonIK3D` (deprecated) | IK framework (4.6+): `TwoBoneIK3D`, `FABRIK3D`, `CCDIK3D`, `SplineIK3D`, `JacobianIK3D` |
| `ARVROrigin`, `ARVRServer` | `XROrigin3D`, `XRServer` |
| `VisualServer`, `Physics2DServer` | `RenderingServer`, `PhysicsServer2D` |
| `Reference` | `RefCounted` |
| `StreamTexture` | `CompressedTexture2D` |
| `NetworkedMultiplayerENet`, `get_tree().network_peer` | `ENetMultiplayerPeer`, `multiplayer.multiplayer_peer` |
| `is_network_master()` | `is_multiplayer_authority()` |

## Members and APIs
| Old | 4.8 |
|---|---|
| `translation` (Spatial), `rect_position`, `rect_min_size`, `margin_*` | `position`, `position`, `custom_minimum_size`, `offset_*` |
| `update()` on CanvasItem | `queue_redraw()` |
| `get_tree().change_scene(path)` | `change_scene_to_file(path)`, `change_scene_to_packed(ps)`, `change_scene_to_node(node)` (4.7) |
| `File.new().open()`, `Directory` | `FileAccess.open(path, FileAccess.READ)`, `DirAccess.open()` (static) |
| `OS.get_ticks_msec()`, `OS.get_datetime()` | `Time.get_ticks_msec()`, `Time.get_datetime_dict_from_system()` |
| `OS.window_size`, `OS.window_fullscreen` | `get_window().size`, `DisplayServer.window_set_mode(...)` |
| `InputEventKey.scancode`, `BUTTON_LEFT` | `keycode`/`physical_keycode`, `MOUSE_BUTTON_LEFT` |
| `AnimationPlayer.playback_speed` | `speed_scale` |
| `RigidBody.mode = MODE_STATIC/KINEMATIC` | `freeze = true` + `freeze_mode` |
| `add_central_force` (continuous), `applied_force` | `apply_central_force` (per frame) or `constant_force` |
| `contacts_reported` | `max_contacts_reported` (+ `contact_monitor = true`) |
| `is_a_parent_of` | `is_ancestor_of` |
| `.tscn` with `format=2` | `format=3`. Scenes saved in 4.6+ carry `unique_id=` on nodes, and `load_steps` is gone |

## 4.x changes old 4.x code still trips on
- `Resource.duplicate(true)` no longer deep-copies external sub-resources (4.5). Use `duplicate_deep()`.
- `Node.get_rpc_config` became `get_node_rpc_config` (4.5).
- `StreamPeerTCP.poll/get_status` and `TCPServer.is_connection_available/stop` moved to their base classes `StreamPeerSocket`/`SocketServer` (4.6). GDScript calls still work.
- BlendSpace1D/2D `sync` (bool) became `sync_mode` (enum) (4.7).
- `RichTextLabel.add_image(..., width_in_percent)` became a `width_unit: ImageUnit` argument (4.7).
- In 4.7, a GDScript override of a method with a typed return must itself return on every path (`return null` where needed).
- In 4.7, keyboard and mouse events report `InputEvent.DEVICE_ID_KEYBOARD`/`DEVICE_ID_MOUSE` instead of `0`.
- `Node3D._enter_world`/`_exit_world` were removed (4.8). Use `NOTIFICATION_ENTER_WORLD`/`NOTIFICATION_EXIT_WORLD` in `_notification`.
- `Image.compress(mode, source, astc_format)`: the third argument is an `Image.CompressProfile` (4.8).
- `ClassDB.can_instantiate("MyScriptClass")` is false for `class_name` scripts (4.8). Use `ProjectSettings.get_global_class_list()`.
- Editor main screens: `_has_main_screen()` + `get_editor_main_screen()` are deprecated (4.8). Add an `EditorDock` with `default_slot = EditorDock.DOCK_SLOT_MAIN_SCREEN`.
- `SpinBox.prefix`/`suffix` are deprecated (4.8): `spin.format = "%d px"`.
- Don't write your own Alt+Enter fullscreen toggle: 4.8 has one (action `ui_toggle_fullscreen`).
- `"""docstring"""` at the top of a function is not a comment: 4.8 warns about the standalone expression. Use `##` doc comments.
