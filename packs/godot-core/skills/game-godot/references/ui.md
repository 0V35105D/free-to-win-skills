# Godot 4.8: ui

**Sections:** Layout fundamentals · Multi-resolution and devices · Theme instead of per-node overrides · Focus and navigation (required for gamepad and console) · Text · Accessibility (4.5+, AccessKit) · HUD over 3D and world-space UI · Common mistakes · Menu: initial focus, theme sounds (4.8), gamepad-friendly back, juicy hover (offset_transform) · Mobile safe area (notches, rounded corners) · Inventory slot with drag and drop · Search list with FuzzySearch, fit-to-box title, SpinBox format (4.8) · Health bar that follows a 3D target (unproject)

Build UI as scenes (`ui/hud/hud.tscn`) made in the editor, or with `scripts/scene_edit.py`. Scripts only fill in data and react. Input actions and gamepads are in [input.md](input.md).

## Layout fundamentals
- **Containers do the layout.** Use `VBoxContainer`/`HBoxContainer`, `GridContainer`, `MarginContainer` (padding), `PanelContainer` (background), `CenterContainer`, `ScrollContainer`, `FlowContainer` (wrapping tags/items), `AspectRatioContainer`, `TabContainer`, `FoldableContainer` (4.5+) and `SplitContainer`. Children of containers ignore their own anchors and position.
- Size flags decide each child's share: `size_flags_horizontal = SIZE_EXPAND_FILL` (+ `size_flags_stretch_ratio`), `SIZE_SHRINK_CENTER`, and so on. `custom_minimum_size` sets a floor.
- The root of a UI scene is a `Control` with `set_anchors_and_offsets_preset(PRESET_FULL_RECT)`. HUD corners use anchor presets (`PRESET_TOP_LEFT` …) plus a MarginContainer.
- To animate or juice controls inside containers, use the `offset_transform_*` properties (4.7+: `offset_transform_enabled`, `_position`, `_rotation`, `_scale`, `_pivot_ratio`, `_visual_only`). Containers don't overwrite them, unlike `position`/`scale`. `pivot_offset_ratio` (4.6+) sets a pivot as a fraction of size, so (0.5, 0.5) is the center.
- `mouse_filter`: `STOP` (default for most), `PASS`, or `IGNORE` for decorative overlays that would otherwise block clicks to the game. Use `mouse_behavior_recursive`/`focus_behavior_recursive` (4.5+) to disable a whole subtree.

## Multi-resolution and devices
- New projects (4.7+) use stretch mode `canvas_items` + aspect `expand`. Design at 1920×1080 (or 1280×720) and anchor to edges so wider and taller screens just reveal more space. Pixel-art games use `viewport` + integer scaling (see [2d.md](2d.md)).
- Mobile safe area (notches): read `DisplayServer.get_display_safe_area()` and pad the root MarginContainer (code below).
- Text size: minimum ~24 px at 1080p for TV/console legibility, and touch targets of at least ~48 px at the base resolution.
- `Window.content_scale_factor` gives a user-facing "UI scale" option.

## Theme instead of per-node overrides
- Make one `Theme` resource (`ui/theme/main_theme.tres`) and set it on the root Control, or project-wide in `gui/theme/custom`. Define default fonts, sizes and StyleBoxes there.
- Variants: set `theme_type_variation = &"DangerButton"` on a node, and define `DangerButton` (base type `Button`) in the theme. This is better than scattered `add_theme_*_override` calls.
- **Sounds (4.8):** a theme carries sound items next to colors and fonts. Set `pressed_sound`, `hover_sound` and `focus_sound` for `Button` (lists have `item_selected_sound`, sliders `value_changed_sound`, text fields `text_changed_sound`) in the Theme editor or with `theme.set_sound(&"pressed_sound", &"Button", stream)`. One node: `add_theme_sound_override()`. They play on the bus named by `audio/buses/gui_theme_bus` (default Master), so point it at a `UI` bus. No AudioStreamPlayer wiring for menu clicks.
- Fonts: use `FontFile` with `FontVariation` for weight and spacing. For crisp text at any scale, enable MSDF on the font import (great for world-space labels).

## Focus and navigation (required for gamepad and console)
- Every interactive control needs `focus_mode = FOCUS_ALL`. Call `grab_focus()` on the first button when a menu opens. 4.6+ separates mouse and keyboard focus: `grab_focus(true)` focuses without showing the outline.
- Godot picks neighbors automatically, by geometry. Projects created in 4.8 use the **Balloon** strategy (closest *and* best aligned); older projects keep Legacy until you change `gui/common/auto_focus_strategy`. Override with `focus_neighbor_*`/`focus_next` in grids and odd layouts.
- Built-in actions `ui_accept`, `ui_cancel`, `ui_up/down/left/right`, `ui_focus_next` already map to arrows, Enter, Escape and gamepad. Add your own bindings to them, never replace them.
- Track focus with `get_viewport().gui_focus_changed`, for example for sounds or scrolling into view. Make sure no menu is ever left with nothing focused.

## Text
- `Label` (`autowrap_mode`, `text_overrun_behavior`, `LabelSettings` for outline and shadow, stacked effects in 4.5+), `RichTextLabel` (`bbcode_enabled`, `append_text`, `[url]` + `meta_clicked`, `[img height=1em]` in 4.7, custom effects).
- Text that must fit a fixed box (buttons, cards, localized strings): `resize_font_to_fit = true` with `minimum_font_size`/`maximum_font_size` on `Label` and `RichTextLabel` (4.8). Numbers with units: `SpinBox.format = "%d px"` (4.8; `prefix`/`suffix` are deprecated).
- Search boxes: `FuzzySearch.search_all(query, targets)` returns the best matches first (4.8, experimental).
- Localization: write keys or English source text, then `tr("KEY")` / `tr_n()`. Nodes auto-translate their text (`auto_translate_mode`). Add `.po` or `.csv` files in Project Settings → Localization, and switch with `TranslationServer.set_locale("de")`. The editor previews a scene in any project language, or pseudolocalized (4.8), to spot untranslated or overflowing text.

## Accessibility (4.5+, AccessKit)
Standard controls are announced automatically, on Android and iOS too since 4.8. Give icon-only buttons `accessibility_name`, use `accessibility_description` for extra context and `accessibility_live` for changing status text. Keep focus order logical, because screen readers follow it.

## HUD over 3D and world-space UI
- HUD: a `CanvasLayer` with your Control tree, so it ignores the camera.
- World-space health bars: either `Label3D`/`Sprite3D` (billboard), or a `SubViewport` holding Controls rendered to a `ViewportTexture` on a quad. Projecting a 3D point with `camera.unproject_position()` onto a 2D control is also cheap.

## Common mistakes
- Setting `position`/`size` on children of containers (it gets overwritten). Use size flags, minimum size or offset transforms instead.
- Full-screen invisible Controls with `mouse_filter = STOP` that block game input.
- Menus that can't be closed or navigated without a mouse.
- Hard-coded strings in code that never pass through `tr()`.

## Menu: initial focus, theme sounds (4.8), gamepad-friendly back, juicy hover (offset_transform)
```gdscript
extends Control

@export var first_focus: Control
@export var click_sound: AudioStream
@export var move_sound: AudioStream

var _last_tween: Tween

func _ready() -> void:
	# 4.8 theme sounds: every Button below this node clicks and ticks with no AudioStreamPlayer.
	# They play on the bus named by audio/buses/gui_theme_bus. Usually you set them once in the Theme resource.
	if theme == null:
		theme = Theme.new()
	theme.set_sound(&"pressed_sound", &"Button", click_sound)
	theme.set_sound(&"focus_sound", &"Button", move_sound)
	get_viewport().gui_focus_changed.connect(_on_focus_changed)
	for button in find_children("*", "BaseButton", true, false):
		var b := button as BaseButton
		b.offset_transform_enabled = true
		b.offset_transform_pivot_ratio = Vector2(0.5, 0.5)
		b.mouse_entered.connect(b.grab_focus.bind(true))  # 4.6+: focus without the keyboard outline
	if first_focus:
		first_focus.grab_focus.call_deferred()

func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("ui_cancel") and visible:
		hide()
		get_viewport().set_input_as_handled()

func _on_focus_changed(control: Control) -> void:
	if not is_ancestor_of(control):
		return
	if _last_tween:
		_last_tween.kill()
	_last_tween = control.create_tween().set_trans(Tween.TRANS_BACK).set_ease(Tween.EASE_OUT)
	_last_tween.tween_property(control, "offset_transform_scale", Vector2(1.08, 1.08), 0.12).from(Vector2.ONE)
	_last_tween.tween_property(control, "offset_transform_scale", Vector2.ONE, 0.18)
```

## Mobile safe area (notches, rounded corners)
```gdscript
extends MarginContainer

@export var extra_margin := 16

func _ready() -> void:
	get_tree().root.size_changed.connect(_apply)
	_apply()

func _apply() -> void:
	var window := get_tree().root
	var safe := Rect2(DisplayServer.get_display_safe_area())
	var screen := Vector2(DisplayServer.screen_get_size())
	if safe.size == Vector2.ZERO or screen == Vector2.ZERO:
		return
	var to_ui := Vector2(window.get_visible_rect().size) / screen  # screen pixels -> UI units
	add_theme_constant_override("margin_left", int(safe.position.x * to_ui.x) + extra_margin)
	add_theme_constant_override("margin_top", int(safe.position.y * to_ui.y) + extra_margin)
	add_theme_constant_override("margin_right", int((screen.x - safe.end.x) * to_ui.x) + extra_margin)
	add_theme_constant_override("margin_bottom", int((screen.y - safe.end.y) * to_ui.y) + extra_margin)
```

## Inventory slot with drag and drop
```gdscript
class_name InventorySlot
extends PanelContainer

signal item_moved(from_slot: InventorySlot, to_slot: InventorySlot)

@export var item_icon: Texture2D:
	set(value):
		item_icon = value
		if is_node_ready():
			_icon.texture = value

@onready var _icon: TextureRect = $Icon

func _get_drag_data(_at_position: Vector2) -> Variant:
	if item_icon == null:
		return null
	var preview := TextureRect.new()
	preview.texture = item_icon
	preview.custom_minimum_size = Vector2(48, 48)
	preview.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	set_drag_preview(preview)
	return {"slot": self}

func _can_drop_data(_at_position: Vector2, data: Variant) -> bool:
	return data is Dictionary and data.get("slot") is InventorySlot and data["slot"] != self

func _drop_data(_at_position: Vector2, data: Variant) -> void:
	var from: InventorySlot = data["slot"]
	var swapped := item_icon
	item_icon = from.item_icon
	from.item_icon = swapped
	item_moved.emit(from, self)
```

## Search list with FuzzySearch, fit-to-box title, SpinBox format (4.8)
```gdscript
extends VBoxContainer

## Filters an ItemList while the user types, best matches first. FuzzySearch is experimental in 4.8.

@export var title: Label
@export var search_box: LineEdit
@export var list: ItemList
@export var amount: SpinBox

var _entries: PackedStringArray
var _fuzzy := FuzzySearch.new()

func _ready() -> void:
	_fuzzy.max_results = 20
	search_box.text_changed.connect(_refresh)
	# The label picks the largest font size between the two limits that fits its rect
	title.resize_font_to_fit = true
	title.minimum_font_size = 14
	title.maximum_font_size = 48
	# format follows the rules of the % operator and replaces the deprecated prefix/suffix
	amount.format = "%d px"

func set_entries(entries: PackedStringArray) -> void:
	_entries = entries
	_refresh(search_box.text)

func _refresh(query: String) -> void:
	list.clear()
	if query.is_empty():
		for entry in _entries:
			list.add_item(entry)
		return
	for found in _fuzzy.search_all(query, _entries):
		list.add_item(found.target)
```

## Health bar that follows a 3D target (unproject)
```gdscript
extends Control

@export var target: Node3D
@export var height_offset := 2.2

func _process(_delta: float) -> void:
	var cam := get_viewport().get_camera_3d()
	if target == null or cam == null:
		hide()
		return
	var world_pos := target.global_position + Vector3.UP * height_offset
	visible = not cam.is_position_behind(world_pos)
	if visible:
		position = cam.unproject_position(world_pos) - size * Vector2(0.5, 1.0)
```
