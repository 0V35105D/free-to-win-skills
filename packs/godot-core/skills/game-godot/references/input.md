# Godot 4.8: input

**Sections:** Actions, not keys · Gamepads · Rebinding · Mouse · Touch and mobile · Testing input headless · Rebinding with persistence (ConfigFile stores InputEvent resources safely as values) · "Press a key" capture for a rebind button · Last-used device detection for button prompts · Gyro aiming (motion sensors, 4.7+) blended with the right stick · Gamepad touchpad as a cursor (4.8, experimental) · Touch camera: one-finger drag to orbit, pinch to zoom

See the project's actions with `python scripts/project_inspect.py` → `input`. Reuse those action names.

## Actions, not keys
- Define actions in Project Settings → Input Map (stored in `project.godot [input]`). Bind every action to keyboard **and** gamepad from day one. Use physical keycodes (`physical_keycode`) so WASD works on AZERTY.
- Polling in `_physics_process`/`_process`: `Input.is_action_pressed`, `is_action_just_pressed` and `is_action_just_released`.
  Analog values: `Input.get_vector(&"move_left", &"move_right", &"move_up", &"move_down")` returns a circular deadzone and a normalized length. `get_axis(neg, pos)` and `get_action_strength` cover the rest.
- Events: `_unhandled_input(event)` handles gameplay (UI gets first chance in `_gui_input`). `_input` sees everything first, so use it only for global hotkeys and mark them handled with `get_viewport().set_input_as_handled()`. `_shortcut_input` is for menus' shortcuts.
- `event.is_action_pressed(&"jump")` inside event callbacks. Add `allow_echo` for key repeat, and `exact_match` to require exactly those modifiers.
- Keyboard and mouse events report `event.device == InputEvent.DEVICE_ID_KEYBOARD` / `DEVICE_ID_MOUSE` (4.7+), no longer 0. Gamepads keep 0..N. Don't compare `device == 0` to mean "keyboard".
- **Fullscreen (4.8):** the engine toggles it on Alt+Enter (Ctrl+Cmd+F on macOS) through the action `ui_toggle_fullscreen`. Rebind that action instead of writing your own toggle, or turn it off with `display/window/size/enable_toggle_fullscreen_shortcut`.

## Gamepads
- Hot-plug: `Input.joy_connection_changed(device, connected)`, `Input.get_connected_joypads()`, `Input.get_joy_name(device)`, `Input.get_joy_info(device)` (vendor and product IDs). SDL3 drives gamepads since 4.5.
- Rumble: `Input.start_joy_vibration(device, weak, strong, duration)` and `stop_joy_vibration`. On phones, `Input.vibrate_handheld(ms)`.
- **Motion sensors (4.7):** `has_joy_motion_sensors(d)`, `set_joy_motion_sensors_enabled(d, true)`, then `get_joy_gyroscope(d)` (rad/s), `get_joy_accelerometer(d)` and `get_joy_gravity(d)`. Supported on Windows, Linux, macOS and iOS. Since 4.8 the gyro calibrates itself whenever the pad lies still, so no calibration screen is needed (`set_joy_motion_sensors_auto_calibration_enabled(d, false)` plus `start_joy_motion_sensors_calibration` for manual control). Gyro aiming is below.
- **Touchpads (4.8, experimental):** `get_joy_num_touchpads(d)`, `get_joy_touchpad_fingers(d)` (finger IDs), then `get_joy_touchpad_finger_position(d, finger)` (0–1, top-left origin) and `..._pressure`. Only pads that have one report it.
- Lights: `has_joy_light`, `set_joy_light(device, color)`.
- `input_devices/joypads/ignore_joypad_on_unfocused_application` stops controller input and rumble while the window is unfocused. Projects created in 4.8 have it on; turn it on in older ones.
- Several local players: give each player a device ID and read events filtered by `event.device`. The `Input.*` polling functions merge all devices, so poll per device with `Input.get_joy_axis(device, axis)` or route events yourself.

## Rebinding
Change bindings at runtime with `InputMap.action_erase_events`/`action_add_event`, and save them yourself (ConfigFile with serialized events; code below). Load them at startup. `InputMap.load_from_project_settings()` resets to defaults. For button prompts, show `event.as_text()` for keys, or map `JoyButton` to your own icon set per controller family (detect it from `get_joy_name`).

## Mouse
- FPS look: `Input.mouse_mode = Input.MOUSE_MODE_CAPTURED` and `InputEventMouseMotion.relative` in `_unhandled_input`. Never use `_process` mouse deltas. Release the mouse on pause or Escape.
- `Input.use_accumulated_input = false` gives raw per-event motion for drawing apps. The default accumulation is fine for games.

## Touch and mobile
- `InputEventScreenTouch` (index, pressed, double_tap, and `long_press` on Android/iOS since 4.8) and `InputEventScreenDrag` (relative, velocity). Gestures: `InputEventMagnifyGesture` and `InputEventPanGesture`.
- `input_devices/pointing/emulate_mouse_from_touch` is on by default, so buttons work with touch. Turn `emulate_touch_from_mouse` on to test touch on desktop.
- **`VirtualJoystick` (4.7):** set `joystick_mode` (FIXED, DYNAMIC or FOLLOWING), `action_left/right/up/down` (it feeds those actions, so `get_vector` just works), `deadzone_ratio` and `visibility_mode = VISIBILITY_WHEN_TOUCHED`. Signals: `pressed`, `released`, `tapped`, `flicked`.
- `TouchScreenButton` (CanvasItem) triggers an `action` and supports multitouch. Regular `Button` is fine for menus.
- Show touch controls only when touch is present: `DisplayServer.is_touchscreen_available()`.
- Phone tilt: `Input.get_device_orientation()` (4.8, experimental) returns a drift-free `Quaternion` once `input_devices/sensors/enable_device_orientation` is on. Raw `get_accelerometer()`/`get_gyroscope()` still exist.

## Testing input headless
Inject events in tests: `Input.parse_input_event(ev)`, or `Input.action_press(&"jump")` / `action_release`.

## Rebinding with persistence (ConfigFile stores InputEvent resources safely as values)
```gdscript
extends Node

const PATH := "user://input.cfg"
const REBINDABLE: Array[StringName] = [&"move_left", &"move_right", &"move_up", &"move_down", &"jump"]

func _ready() -> void:
	load_bindings()

func rebind(action: StringName, event: InputEvent, slot_is_gamepad: bool) -> void:
	for old in InputMap.action_get_events(action):
		var old_is_pad := old is InputEventJoypadButton or old is InputEventJoypadMotion
		if old_is_pad == slot_is_gamepad:
			InputMap.action_erase_event(action, old)
	InputMap.action_add_event(action, event)
	save_bindings()

func save_bindings() -> void:
	var cfg := ConfigFile.new()
	for action in REBINDABLE:
		cfg.set_value("bindings", action, InputMap.action_get_events(action))
	cfg.save(PATH)

func load_bindings() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(PATH) != OK:
		return
	for action in REBINDABLE:
		var events: Array = cfg.get_value("bindings", action, [])
		if events.is_empty():
			continue
		InputMap.action_erase_events(action)
		for ev in events:
			if ev is InputEvent:
				InputMap.action_add_event(action, ev)

func reset_to_defaults() -> void:
	InputMap.load_from_project_settings()
	DirAccess.remove_absolute(PATH)
```

## "Press a key" capture for a rebind button
```gdscript
extends Button

signal captured(event: InputEvent)

@export var gamepad := false

var _listening := false

func _ready() -> void:
	pressed.connect(func() -> void:
		_listening = true
		text = "Press %s..." % ("a button" if gamepad else "a key"))

func _input(event: InputEvent) -> void:
	if not _listening or not event.is_pressed() or event.is_echo():
		return
	var ok := (event is InputEventJoypadButton) if gamepad else (event is InputEventKey or event is InputEventMouseButton)
	if event is InputEventJoypadMotion and gamepad and absf(event.axis_value) > 0.6:
		var motion := event as InputEventJoypadMotion
		motion.axis_value = signf(motion.axis_value)
		ok = true
	if ok:
		_listening = false
		text = event.as_text()
		captured.emit(event)
		get_viewport().set_input_as_handled()
```

## Last-used device detection for button prompts
```gdscript
extends Node

signal device_changed(kind: StringName)

## Lower-case parts of get_joy_name() for pads whose face buttons carry symbols, not letters.
## Fill it from the names your supported pads really report.
@export var symbol_pads: PackedStringArray = []

var kind: StringName = &"keyboard"

func _input(event: InputEvent) -> void:
	var next := kind
	if event is InputEventJoypadButton or (event is InputEventJoypadMotion and absf(event.axis_value) > 0.3):
		var pad_name := Input.get_joy_name(event.device).to_lower()
		next = &"pad_letters"
		for part: String in symbol_pads:
			if pad_name.contains(part):
				next = &"pad_symbols"
	elif event is InputEventKey or event is InputEventMouseButton:
		next = &"keyboard"
	elif event is InputEventScreenTouch:
		next = &"touch"
	if next != kind:
		kind = next
		device_changed.emit(kind)
```

## Gyro aiming (motion sensors, 4.7+) blended with the right stick
```gdscript
extends Node3D

@export var device := 0
@export var gyro_sensitivity := 1.0
@export var stick_speed := 3.0

@onready var pivot: Node3D = $CameraPivot

func _ready() -> void:
	# 4.8 calibrates the gyro by itself while the pad rests, so there is no calibration step here
	if Input.has_joy_motion_sensors(device):
		Input.set_joy_motion_sensors_enabled(device, true)

func _process(delta: float) -> void:
	var look := Vector2(Input.get_joy_axis(device, JOY_AXIS_RIGHT_X), Input.get_joy_axis(device, JOY_AXIS_RIGHT_Y))
	if look.length() < 0.15:
		look = Vector2.ZERO
	rotate_y(-look.x * stick_speed * delta)
	pivot.rotate_x(-look.y * stick_speed * delta)
	if Input.is_joy_motion_sensors_enabled(device):
		var gyro := Input.get_joy_gyroscope(device)  # rad/s: x pitch, y yaw, z roll
		rotate_y(gyro.y * gyro_sensitivity * delta)
		pivot.rotate_x(gyro.x * gyro_sensitivity * delta)
	pivot.rotation.x = clampf(pivot.rotation.x, -1.4, 1.4)
```

## Gamepad touchpad as a cursor (4.8, experimental)
```gdscript
extends Control

## Moves a cursor Control with the first finger on a gamepad touchpad.

@export var device := 0
@export var cursor: Control

func _process(_delta: float) -> void:
	if Input.get_joy_num_touchpads(device) == 0:
		return
	var fingers := Input.get_joy_touchpad_fingers(device)
	cursor.visible = not fingers.is_empty()
	if fingers.is_empty():
		return
	# 0..1 on both axes, (0, 0) = top-left corner of the touchpad
	var uv := Input.get_joy_touchpad_finger_position(device, fingers[0])
	cursor.position = uv * size - cursor.size * 0.5
```

## Touch camera: one-finger drag to orbit, pinch to zoom
```gdscript
extends Camera3D

@export var orbit_speed := 0.005
@export var zoom_speed := 0.01

var _touches: Dictionary[int, Vector2] = {}
var _last_pinch := 0.0

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventScreenTouch:
		if event.pressed:
			_touches[event.index] = event.position
		else:
			_touches.erase(event.index)
		_last_pinch = 0.0
	elif event is InputEventScreenDrag:
		_touches[event.index] = event.position
		if _touches.size() == 1:
			get_parent().rotate_y(-event.relative.x * orbit_speed)
		elif _touches.size() == 2:
			var points := _touches.values()
			var dist: float = (points[0] as Vector2).distance_to(points[1])
			if _last_pinch > 0.0:
				position.z = clampf(position.z - (dist - _last_pinch) * zoom_speed, 2.0, 30.0)
			_last_pinch = dist
```
