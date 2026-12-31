extends Node
## Mode A driver: runs NNNN.jsonl command files from the agent folder and answers in trace.jsonl.
## The game stays paused except while a command advances it, so it never runs ahead of the agent.
## Each line is {"cmd": "<verb>", "args": [...]}. Verbs are fixed: no eval and no method calls.

signal ticked

## Argument types per verb: s = String, i = whole number of at least 1, a = Array of Strings.
const VERBS: Dictionary[String, String] = {
	"waitfor": "si", "step": "i", "action": "ss", "click": "s",
	"dump": "", "trace": "ia", "shot": "s", "quit": "",
}

var _dir: String = ""
var _trace: FileAccess
var _file_name: RegEx = RegEx.create_from_string("^[0-9]{4,}\\.jsonl$")
var _comparison: RegEx = RegEx.create_from_string("^(.+?) (==|!=|<=|>=|<|>) (.+)$")
var _tick: int = 0  # Physics ticks the game has run, not counting the paused ones.
var _held: bool = true
var _game_paused: bool = false  # What the game itself wants, put back while it advances.
var _failed: int = 0
var _quitting: bool = false


## Prepares the agent folder. Returns the problem, or "".
func open(dir: String) -> String:
	_dir = dir
	if FileAccess.file_exists(dir.path_join("trace.jsonl")) or DirAccess.dir_exists_absolute(dir.path_join("done")):
		return "the agent folder already holds an earlier run: " + dir
	if DirAccess.make_dir_recursive_absolute(dir.path_join("done")) != OK:
		return "cannot create " + dir
	_trace = FileAccess.open(dir.path_join("trace.jsonl"), FileAccess.WRITE)
	return "" if _trace != null else "cannot write in " + dir


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	process_physics_priority = 2147483647  # Last, so a tick is complete when the bridge sees it.
	if DisplayServer.get_name() == "headless":
		# A headless window shrinks to 64x64 on entering the tree, which leaves most buttons outside it.
		get_tree().root.size = Vector2i(ProjectSettings.get_setting("display/window/size/viewport_width"),
				ProjectSettings.get_setting("display/window/size/viewport_height"))
	_run()


func _physics_process(_delta: float) -> void:
	if not _held:
		_tick += 1
	ticked.emit()


func _run() -> void:
	while get_tree().current_scene == null:
		await ticked
	while not _quitting:
		var file: String = _next_file()
		if file.is_empty():
			OS.delay_msec(2)
			await ticked
		else:
			await _run_file(file)
	get_tree().quit(1 if _failed > 0 else 0)


## The lowest numbered command file. A .tmp file is still being written.
func _next_file() -> String:
	var next: String = ""
	for file: String in DirAccess.get_files_at(_dir):
		if _file_name.search(file) != null and (next.is_empty() or file.to_int() < next.to_int()):
			next = file
	return next


func _run_file(file: String) -> void:
	var lines: PackedStringArray = FileAccess.get_file_as_string(_dir.path_join(file)).split("\n", false)
	if lines.is_empty():
		_record(file, "", {"error": "empty command file"})
	for line: String in lines:
		var json: JSON = JSON.new()  # JSON.parse_string() would log an engine error on bad input.
		if json.parse(line) != OK:
			_record(file, line, {"error": "bad JSON: " + json.get_error_message()})
			continue
		var problem: String = _command_problem(json.data)
		if not problem.is_empty():
			_record(file, json.data, {"error": problem})
			continue
		_record(file, json.data, await _execute(json.data["cmd"], json.data.get("args", [])))
		if _quitting:
			break
	# Moved last: once a file is in done/, its answers are in trace.jsonl.
	if DirAccess.rename_absolute(_dir.path_join(file), _dir.path_join("done").path_join(file)) != OK:
		push_error("agent bridge: cannot move " + file + " to done/")
		_failed += 1
		_quitting = true


func _record(file: String, command: Variant, answer: Dictionary) -> void:
	var line: Dictionary = {"seq": file.to_int(), "tick": _tick, "cmd": command, "ok": not answer.has("error")}
	line.merge(answer)
	if answer.has("error"):
		_failed += 1
	_trace.store_line(JSON.stringify(line, "", false))
	_trace.flush()


func _command_problem(command: Variant) -> String:
	if not command is Dictionary or not command.get("cmd") is String or not command.get("args", []) is Array:
		return "expected {\"cmd\": \"<verb>\", \"args\": [...]}"
	var verb: String = command["cmd"]
	var args: Array = command.get("args", [])
	if not VERBS.has(verb):
		return "unknown verb, use one of " + ", ".join(VERBS.keys())
	var types: String = VERBS[verb]
	if args.size() != types.length():
		return "%s takes %d argument(s)" % [verb, types.length()]
	for index: int in args.size():
		var arg: Variant = args[index]
		var fits: bool = false
		match types[index]:
			"s":
				fits = arg is String
			"i":
				fits = (arg is float or arg is int) and arg >= 1 and arg == floorf(arg)
			"a":
				fits = arg is Array and not arg.is_empty() and arg.all(func(item: Variant) -> bool: return item is String)
		if not fits:
			return "%s: argument %d is not valid" % [verb, index + 1]
	return ""


func _execute(verb: String, args: Array) -> Dictionary:
	match verb:
		"waitfor":
			return await _wait_for(args[0], int(args[1]))
		"step":
			_release()
			for index: int in int(args[0]):
				await ticked
			_hold()
			return {"data": {"ticks": int(args[0])}}
		"action":
			return await _action(args[0], args[1])
		"click":
			return await _click(args[0])
		"dump":
			return {"data": _dump()}
		"trace":
			return await _sample(int(args[0]), args[1])
		"shot":
			return await _shot(args[0])
	_quitting = true
	return {"data": {"failed": _failed}}


## Lets the game run from the next tick on.
func _release() -> void:
	_held = false
	get_tree().paused = _game_paused


func _hold() -> void:
	_held = true
	_game_paused = get_tree().paused
	get_tree().paused = true


## Conditions: "exists <node>", "missing <node>" or "<node>:<property> <op> <JSON value>".
func _wait_for(condition: String, ticks: int) -> Dictionary:
	var state: Dictionary = _check(condition)
	var waited: int = 0
	_release()
	while not state.has("error") and not state["met"] and waited < ticks:
		await ticked
		waited += 1
		state = _check(condition)
	_hold()
	if state.has("error"):
		return state
	if not state["met"]:
		return {"error": "not met after %d ticks, last value %s" % [waited, JSON.stringify(state["value"])]}
	return {"data": {"ticks": waited, "value": state["value"]}}


func _check(condition: String) -> Dictionary:
	for word: String in ["exists ", "missing "]:
		if condition.begins_with(word):
			var found: bool = _node(condition.trim_prefix(word)) != null
			return {"met": found == (word == "exists "), "value": found}
	var parts: RegExMatch = _comparison.search(condition)
	var json: JSON = JSON.new()
	if parts == null or json.parse(parts.get_string(3)) != OK:
		return {"error": "bad condition: " + condition}
	var field: Dictionary = _read(parts.get_string(1))
	if field.has("error"):
		return field
	var left: Variant = _plain(field["value"])
	var right: Variant = json.data
	var op: String = parts.get_string(2)
	var numbers: bool = (left is int or left is float) and (right is int or right is float)
	if op in ["==", "!="]:
		var equal: bool = left == right if numbers or typeof(left) == typeof(right) else false
		return {"met": equal == (op == "=="), "value": left}
	if not numbers:
		return {"error": "%s needs two numbers, got %s" % [op, JSON.stringify(left)]}
	var met: bool = left < right if op.begins_with("<") else left > right
	return {"met": met or (op.length() == 2 and left == right), "value": left}


func _action(action: String, state: String) -> Dictionary:
	if not InputMap.has_action(action):
		return {"error": "no such action: " + action}
	if state not in ["down", "up"]:
		return {"error": "the state is down or up"}
	var event: InputEventAction = InputEventAction.new()
	event.action = action
	event.pressed = state == "down"
	_release()
	_send(event)
	await ticked  # One tick, so the game sees "just pressed" before it is paused again.
	_hold()
	return {"data": {"pressed": Input.is_action_pressed(action)}}


func _click(path: String) -> Dictionary:
	var item: CanvasItem = _node(path) as CanvasItem
	if item == null:
		return {"error": "no such Control or Node2D: " + path}
	var window: Window = get_tree().root
	if item.get_viewport() != window:
		return {"error": "only nodes in the main window can be clicked"}
	if not item.is_visible_in_tree():
		return {"error": "not visible: " + path}
	if item is BaseButton and item.disabled:
		return {"error": "disabled: " + path}
	var middle: Vector2 = item.size / 2.0 if item is Control else Vector2.ZERO
	middle = item.get_global_transform_with_canvas() * middle
	if not window.get_visible_rect().has_point(middle):
		return {"error": "outside the window: " + path}
	middle = window.get_final_transform() * middle

	_release()
	var motion: InputEventMouseMotion = InputEventMouseMotion.new()
	motion.position = middle
	motion.global_position = middle
	_send(motion)
	var hit: Control = window.gui_get_hovered_control()
	if hit != item if item is Control else hit != null:
		if hit == null or not item.is_ancestor_of(hit):
			_hold()
			return {"error": "the pointer hits %s instead" % ("nothing" if hit == null else str(hit.get_path()))}
	for pressed: bool in [true, false]:
		var button: InputEventMouseButton = InputEventMouseButton.new()
		button.button_index = MOUSE_BUTTON_LEFT
		button.button_mask = MOUSE_BUTTON_MASK_LEFT if pressed else 0
		button.pressed = pressed
		button.position = middle
		button.global_position = middle
		_send(button)
		await ticked
	_hold()
	return {"data": {"x": middle.x, "y": middle.y}}


func _send(event: InputEvent) -> void:
	Input.parse_input_event(event)
	Input.flush_buffered_events()


func _sample(ticks: int, fields: Array) -> Dictionary:
	var rows: Array = []
	_release()
	for index: int in ticks:
		await ticked
		var row: Array = [_tick]
		for field: String in fields:
			var state: Dictionary = _read(field)
			if state.has("error"):
				_hold()
				return state
			row.append(_plain(state["value"]))
		rows.append(row)
	_hold()
	return {"data": {"fields": fields, "rows": rows}}


func _shot(file: String) -> Dictionary:
	if file != file.get_file() or file.get_extension() != "png":
		return {"error": "give a plain file name ending in .png"}
	if DisplayServer.get_name() == "headless":
		return {"error": "headless Godot draws nothing, run under gamescope"}
	await RenderingServer.frame_post_draw
	var image: Image = get_tree().root.get_texture().get_image()
	var saved: Error = image.save_png(_dir.path_join(file))
	await ticked
	if saved != OK:
		return {"error": "could not save " + file}
	return {"data": {"file": file, "width": image.get_width(), "height": image.get_height()}}


func _dump() -> Dictionary:
	var nodes: Array = []
	for child: Node in get_tree().root.get_children():
		if child != self:
			_describe(child, nodes)
	return {"scene": get_tree().current_scene.scene_file_path if get_tree().current_scene else "",
			"game_paused": _game_paused, "nodes": nodes}


func _describe(node: Node, into: Array) -> void:
	var entry: Dictionary = {"path": str(node.get_path()), "class": node.get_class()}
	if node is CanvasItem or node is Node3D:
		entry["visible"] = node.is_visible_in_tree()
	if node is Control:
		entry["rect"] = _plain(node.get_global_rect())
	elif node is Node2D or node is Node3D:
		entry["position"] = _plain(node.global_position)
	for property: String in ["text", "disabled"]:
		if property in node:
			entry[property] = _plain(node.get(property))
	var vars: Dictionary = {}
	for property: Dictionary in node.get_property_list():
		if property["usage"] & PROPERTY_USAGE_SCRIPT_VARIABLE:
			vars[property["name"]] = _plain(node.get(property["name"]))
	if not vars.is_empty():
		entry["vars"] = vars
	into.append(entry)
	for child: Node in node.get_children():
		_describe(child, into)


func _node(path: String) -> Node:
	return get_tree().root.get_node_or_null(NodePath(path.trim_prefix("/root/")))


## Reads "<node>:<property>[:<part>]", such as "Main/Hero:position:x".
func _read(field: String) -> Dictionary:
	var path: NodePath = NodePath(field)
	var node: Node = _node(str(path.get_concatenated_names()))
	if node == null:
		return {"error": "no such node: " + field}
	if path.get_subname_count() == 0 or not path.get_subname(0) in node:
		return {"error": "no such property: " + field}
	var value: Variant = node.get_indexed(NodePath(":" + str(path.get_concatenated_subnames())))
	if value == null and path.get_subname_count() > 1:
		return {"error": "no value at " + field}
	return {"value": value}


## Turns a value into something JSON can hold.
func _plain(value: Variant) -> Variant:
	match typeof(value):
		TYPE_NIL, TYPE_BOOL, TYPE_INT, TYPE_STRING:
			return value
		TYPE_FLOAT:
			return value if is_finite(value) else str(value)
		TYPE_VECTOR2, TYPE_VECTOR2I:
			return [value.x, value.y]
		TYPE_VECTOR3, TYPE_VECTOR3I:
			return [value.x, value.y, value.z]
		TYPE_RECT2, TYPE_RECT2I:
			return [value.position.x, value.position.y, value.size.x, value.size.y]
	return str(value)
