# Godot 4.8: export-platforms

**Sections:** Presets and templates · CLI · Platform notes · Phones: screen, touch, lifecycle · Web · Safe-area MarginContainer (notches, rounded corners, home indicator) · App lifecycle and Android back button (autoload) · Touch camera: one-finger pan, two-finger pinch zoom (2D) · Haptic feedback helper (phone + gamepad, respects a setting) · One store API on every platform (wraps native plugins) · Web: JavaScript bridge, file download, audio unlock · Runtime permission request (Android)

Touch controls and `VirtualJoystick` are in [input.md](input.md), UI layout in [ui.md](ui.md), renderer limits in [3d.md](3d.md).

## Presets and templates
- `export_presets.cfg` (commit it) holds the presets. **Secrets go to `.godot/export_credentials.cfg`** (never commit `.godot/`). Create presets in the editor (Project → Export; 4.8 has a filter box for options). A preset written by hand needs `name`, `platform`, `runnable`, `export_filter`, `include_filter`, `exclude_filter`, `export_path` and a `[preset.N.options]` section.
- List a platform's options and defaults with `api_lookup.py EditorExportPlatformWindows` (also `...Android`, `...Web`, `...MacOS`, `...LinuxBSD`, `...IOS`).
- Feature tags: platform (`windows`, `android`, `web`), `debug`/`release`, `dedicated_server`, plus custom tags per preset (`demo`, `steam`). Test with `OS.has_feature("steam")` and override project settings per tag.
- Resources: export everything, selected scenes or resources, or "Dedicated Server" (strips textures and audio). Exclude `test/`, `*.md` and dev tools with `exclude_filter`.
- **Shader baker:** `shader_baker/enabled = true` per preset removes first-run shader hitches (slower export).
- **Templates must match the editor exactly:** `4.8.stable` for the standard editor. Install them from Editor → Manage Export Templates. In CI, download the engine and the templates only through a script that checks the published SHA-512 before unpacking, and pin the version in one place.

## CLI
`godot --headless --path P --export-release "<preset>" build/game.exe` (also `--export-debug`, `--export-pack out.pck|.zip`, `--export-patch out.pck --patches base.pck`). Run `--import` first on fresh clones. The output folder must exist. Exit code 0 doesn't always mean success, so check that the artifact exists and is newer than the run.

## Platform notes
| Platform | Must know |
|---|---|
| Windows | `binary_format/embed_pck` gives a single exe. Sign with `codesign/*` or env vars `GODOT_WINDOWS_CODESIGN_IDENTITY/_IDENTITY_TYPE/_PASSWORD`. Ship the console wrapper only for debugging. |
| macOS | Sign and notarize, or Gatekeeper blocks the app: `GODOT_MACOS_CODESIGN_CERTIFICATE_FILE/_PASSWORD`, `GODOT_MACOS_NOTARIZATION_API_UUID/_API_KEY/_API_KEY_ID`. Universal by default; 4.8 can export one architecture (`binary_format/architecture` = `arm64` or `x86_64`) at about half the size. |
| Linux | x86_64 and arm64 templates. Ship the `.pck` alongside or embed it. |
| Android | **4.8: Project → Setup Android Build… downloads the Java and Android SDKs** and keeps the Gradle project in `res://android/build` valid (it is recreated after an editor upgrade). Keystores: `keystore/*` or `GODOT_ANDROID_KEYSTORE_RELEASE_PATH/_USER/_PASSWORD` (and `_DEBUG_*`). Gradle build (`gradle_build/use_gradle_build`) is required for plugins, AAB (Google Play) and AAR (embed in another app); turn on `gradle_build/minification` for release. Ship arm64-v8a. |
| iOS | The export is an Xcode project: build and sign in Xcode on macOS. `.gdip` plugins can pull Swift Package Manager dependencies (4.8). |
| Web | Compatibility renderer only. See "Web" below for threads and hosting. |
| Server | A preset with "Dedicated Server" resources and the `dedicated_server` tag, run with `--headless`. |

Consoles need a licensed porting partner. Steam: GodotSteam (GDExtension), with `steam_appid.txt` next to the exe during development only. PCK encryption needs custom templates built with `GODOT_SCRIPT_ENCRYPTION_KEY`; it deters casual extraction and isn't DRM.

## Phones: screen, touch, lifecycle
- Renderer: Mobile for modern phones with 3D (`rendering_method.mobile`), Compatibility for old Android and widest reach. Import textures with `rendering/textures/vram_compression/import_etc2_astc = true`.
- Stretch `canvas_items` + aspect `expand`. Design for 16:9, test 19.5:9 phones and 4:3 tablets, anchor the HUD to corners. Orientation: `display/window/handheld/orientation` or `DisplayServer.screen_set_orientation()`.
- **Safe area:** `DisplayServer.get_display_safe_area()` (screen pixels) and `get_display_cutouts()`. Convert to viewport units and pad a `MarginContainer` around the HUD. Backgrounds go edge to edge; buttons stay inside.
- Touch targets ≥ 48 dp. `emulate_mouse_from_touch` (default on) makes Controls work with taps. For gameplay use `InputEventScreenTouch`/`InputEventScreenDrag` with `index`, and track two touches yourself for pinch. Long press: `InputEventScreenTouch.long_press` (4.8; the long-press-as-right-click setting is deprecated). Test on desktop with `emulate_touch_from_mouse`.
- Virtual keyboard: `LineEdit.virtual_keyboard_type`. Shift the UI by `DisplayServer.virtual_keyboard_get_height()`.

| Event | Do |
|---|---|
| `NOTIFICATION_APPLICATION_PAUSED` | **save now** (iOS kills the app after ~5 s), pause audio and the game |
| `NOTIFICATION_APPLICATION_RESUMED` | show a pause menu; don't resume gameplay by itself |
| `NOTIFICATION_APPLICATION_FOCUS_OUT`/`_IN` | pause on desktop and browser tab switches too |
| `NOTIFICATION_WM_GO_BACK_REQUEST` (Android back) | set `get_tree().quit_on_go_back = false` and close menus; quit only from the main menu |

Saves go to `user://` (app-private storage on mobile, IndexedDB on Web): write a temp file, then rename.

- **Battery:** `Engine.max_fps = 60` (or 30, as a setting). Menu-only apps: `application/run/low_processor_mode`. 3D: `rendering/scaling_3d/scale` 0.6–0.8, baked lighting, few dynamic shadows. Phones throttle after minutes, so test 15–20 minute sessions on a mid-range device. Logs: `adb logcat -s godot`.
- **Haptics:** `Input.vibrate_handheld(duration_ms, amplitude)` needs the Android `permissions/vibrate` option.
- **Permissions:** tick them in the preset, then ask at the moment of use with `OS.request_permission("android.permission.RECORD_AUDIO")`; the answer arrives on `get_tree().on_request_permissions_result`.
- **Sensors:** `Input.get_accelerometer()`, `get_gyroscope()`, and `Input.get_device_orientation()` (4.8, experimental; turn on `input_devices/sensors/enable_device_orientation`).
- **Plugins:** Android plugins (v2) are AARs or GDExtensions registered by an `EditorExportPlugin`, and need a Gradle build. Reach them with `Engine.has_singleton("Name")` → `Engine.get_singleton("Name")`, always guarded so desktop builds still run.
- **Purchases:** GodotGooglePlayBilling or AndroidIAPP on Android, a StoreKit plugin on iOS. Wrap them in one `Store` autoload with the same signals everywhere, and validate valuable purchases on a server. Gate ads and analytics behind consent (GDPR/ATT).

## Web
- **Threads:** `variant/thread_support = false` (the default) runs on any https host, including itch.io, GitHub Pages and iOS Safari. `true` gives smoother audio and `WorkerThreadPool`, but the server must send `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: require-corp` (itch.io: tick "SharedArrayBuffer support"; elsewhere a PWA with `progressive_web_app/ensure_cross_origin_isolation_headers`).
- **Audio** starts only after a user gesture, so open with a "click to start" screen. Web players default to **Sample** playback, which skips bus effects: set `playback_type = AudioServer.PLAYBACK_TYPE_STREAM` on players that need them.
- **Size:** the engine `.wasm` is tens of MB raw and far smaller with brotli/gzip, which the host must apply. Keep the `.pck` small (compressed textures, Ogg audio, lazy-loaded levels).
- **Rendering:** Compatibility only. Decals work there since 4.8; there's no SDFGI, volumetric fog or SSR.
- GDExtensions need `variant/extensions_support`. Feature tags: `web`, plus `web_android`/`web_ios` for mobile browsers (show touch controls).
- JavaScript: `JavaScriptBridge.eval()`, `get_interface("localStorage")`, `create_callback()` (keep a reference to the result), `download_buffer()` to hand a file to the user.
- Fullscreen, pointer lock and clipboard need a user gesture: call them from an input handler.

## Safe-area MarginContainer (notches, rounded corners, home indicator)
```gdscript
extends MarginContainer

## Wrap the HUD in this. Pads each side by the unsafe area, converted to viewport units.

@export var extra_margin := 8

func _ready() -> void:
	get_viewport().size_changed.connect(_apply)
	_apply()

func _apply() -> void:
	var screen_size := Vector2(DisplayServer.screen_get_size())
	var safe := Rect2(DisplayServer.get_display_safe_area())
	if safe.size.x <= 0.0 or screen_size.x <= 0.0:
		return
	var view := get_viewport().get_visible_rect().size
	var to_view := view / screen_size  # stretch mode makes viewport units differ from pixels
	var left := safe.position.x * to_view.x
	var top := safe.position.y * to_view.y
	var right := (screen_size.x - safe.end.x) * to_view.x
	var bottom := (screen_size.y - safe.end.y) * to_view.y
	add_theme_constant_override("margin_left", int(left) + extra_margin)
	add_theme_constant_override("margin_top", int(top) + extra_margin)
	add_theme_constant_override("margin_right", int(right) + extra_margin)
	add_theme_constant_override("margin_bottom", int(bottom) + extra_margin)
```

## App lifecycle and Android back button (autoload)
```gdscript
extends Node

## Autoload "AppLifecycle". Saves on pause, routes the back button to menus.

signal back_requested
signal paused_by_os

var save_callback: Callable

func _ready() -> void:
	get_tree().quit_on_go_back = false  # we decide when back quits
	process_mode = Node.PROCESS_MODE_ALWAYS

func _notification(what: int) -> void:
	match what:
		NOTIFICATION_APPLICATION_PAUSED, NOTIFICATION_APPLICATION_FOCUS_OUT:
			if save_callback.is_valid():
				save_callback.call()  # iOS gives ~5 s before killing a paused app
			get_tree().paused = true
			paused_by_os.emit()
		NOTIFICATION_WM_GO_BACK_REQUEST:
			back_requested.emit()

func quit_from_main_menu() -> void:
	get_tree().quit()
```

## Touch camera: one-finger pan, two-finger pinch zoom (2D)
```gdscript
extends Camera2D

@export var min_zoom := 0.5
@export var max_zoom := 3.0

var _touches: Dictionary[int, Vector2] = {}
var _start_distance := 0.0
var _start_zoom := Vector2.ONE

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventScreenTouch:
		if event.pressed:
			_touches[event.index] = event.position
		else:
			_touches.erase(event.index)
		if _touches.size() == 2:
			_start_distance = _distance()
			_start_zoom = zoom
	elif event is InputEventScreenDrag:
		_touches[event.index] = event.position
		if _touches.size() == 1:
			position -= event.relative / zoom
		elif _touches.size() == 2 and _start_distance > 0.0:
			var factor := _distance() / _start_distance
			zoom = (_start_zoom * factor).clampf(min_zoom, max_zoom)

func _distance() -> float:
	var points := _touches.values()
	return (points[0] as Vector2).distance_to(points[1] as Vector2)
```

## Haptic feedback helper (phone + gamepad, respects a setting)
```gdscript
extends Node

## Autoload "Haptics".

var enabled := true

func pulse(strength := 0.5, duration_ms := 40) -> void:
	if not enabled:
		return
	if OS.has_feature("mobile") or OS.has_feature("web_android"):
		Input.vibrate_handheld(duration_ms, strength)  # Android needs permissions/vibrate
	for pad in Input.get_connected_joypads():
		Input.start_joy_vibration(pad, strength, strength * 0.5, duration_ms / 1000.0)
```

## One store API on every platform (wraps native plugins)
```gdscript
extends Node

## Autoload "Store". Game code only talks to this; platform plugins are optional singletons.

signal purchased(product_id: String)
signal failed(product_id: String, reason: String)

const ANDROID_SINGLETON := "GodotGooglePlayBilling"
const IOS_SINGLETON := "InAppStore"

var _backend: Object

func _ready() -> void:
	for singleton_name in [ANDROID_SINGLETON, IOS_SINGLETON]:
		if Engine.has_singleton(singleton_name):
			_backend = Engine.get_singleton(singleton_name)
			break

func is_available() -> bool:
	return _backend != null or OS.is_debug_build()

func buy(product_id: String) -> void:
	if _backend == null:
		if OS.is_debug_build():
			purchased.emit.call_deferred(product_id)  # fake success in editor/desktop debug
		else:
			failed.emit.call_deferred(product_id, "store unavailable")
		return
	# Call the plugin's own purchase method here, then emit purchased/failed from its callbacks.
	# Validate receipts on your server before granting anything valuable.
	failed.emit.call_deferred(product_id, "not wired for %s" % OS.get_name())
```

## Web: JavaScript bridge, file download, audio unlock
```gdscript
extends Node

var _on_visibility: JavaScriptObject  # keep a reference or the callback is garbage collected

func _ready() -> void:
	if not OS.has_feature("web"):
		return
	var document := JavaScriptBridge.get_interface("document")
	_on_visibility = JavaScriptBridge.create_callback(_visibility_changed)
	document.addEventListener("visibilitychange", _on_visibility)

func _visibility_changed(_args: Array) -> void:
	var hidden: bool = JavaScriptBridge.eval("document.hidden", true)
	get_tree().paused = hidden

func export_save(data: Dictionary) -> void:
	var bytes := JSON.stringify(data, "\t").to_utf8_buffer()
	if OS.has_feature("web"):
		JavaScriptBridge.download_buffer(bytes, "save.json", "application/json")
	else:
		var f := FileAccess.open("user://save_export.json", FileAccess.WRITE)
		f.store_buffer(bytes)

func local_storage_set(key: String, value: String) -> void:
	if OS.has_feature("web"):
		JavaScriptBridge.get_interface("localStorage").setItem(key, value)
```
```gdscript
extends Control

## "Tap to start" screen: browsers only start audio after a user gesture.

@export_file("*.tscn") var next_scene := ""

func _gui_input(event: InputEvent) -> void:
	var tapped: bool = (event is InputEventMouseButton and event.pressed) or (event is InputEventScreenTouch and event.pressed)
	if tapped or event.is_action_pressed("ui_accept"):
		accept_event()
		get_tree().change_scene_to_file(next_scene)
```

## Runtime permission request (Android)
```gdscript
extends Node

signal microphone_ready(granted: bool)

func request_microphone() -> void:
	if not OS.has_feature("android"):
		microphone_ready.emit(true)
		return
	if "android.permission.RECORD_AUDIO" in OS.get_granted_permissions():
		microphone_ready.emit(true)
		return
	get_tree().on_request_permissions_result.connect(_on_result, CONNECT_ONE_SHOT)
	OS.request_permission("android.permission.RECORD_AUDIO")

func _on_result(permission: String, granted: bool) -> void:
	if permission == "android.permission.RECORD_AUDIO":
		microphone_ready.emit(granted)
```
