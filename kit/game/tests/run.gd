extends SceneTree
## Loads every script, scene, resource and shader, then runs each test_* method in tests/test_*.gd.
## A test passes only by returning true with no engine error logged, so one stopped by an error fails.
## Each test gets a fresh suite, built as Suite.new(scene_tree).

const TYPING_RULE: String = "debug/gdscript/warnings/untyped_declaration"


class ErrorCounter extends Logger:
	var count: int = 0
	var _mutex: Mutex = Mutex.new()

	func _log_error(_function: String, _file: String, _line: int, _code: String, _rationale: String,
			_editor_notify: bool, error_type: int, _script_backtraces: Array[ScriptBacktrace]) -> void:
		if error_type != ERROR_TYPE_WARNING:
			_mutex.lock()
			count += 1
			_mutex.unlock()


var errors: ErrorCounter = ErrorCounter.new()
var errors_seen: int = 0
var passed: int = 0
var failures: int = 0


# Autoloads are created after _init() and before _initialize(), so listen from here.
func _init() -> void:
	OS.add_logger(errors)


func _initialize() -> void:
	_run()


func _run() -> void:
	await process_frame  # Autoloads get their _ready().
	if not ProjectSettings.get_setting("debug/gdscript/warnings/enable") \
			or ProjectSettings.get_setting(TYPING_RULE) != 2:
		_fail("project.godot: " + TYPING_RULE + " must be 2 (error), with warnings enabled")
	if _new_errors() > 0:
		_fail("startup: engine error logged by project settings or an autoload")

	var suites: Array[GDScript] = []
	for path: String in _files("res://"):
		var resource: Resource = load(path)
		var problem: String = _problem(path, resource)
		if _new_errors() > 0 and problem.is_empty():
			problem = "engine error logged while loading"
		if not problem.is_empty():
			_fail("load " + path + ": " + problem)
		elif path.begins_with("res://tests/") and path.get_file().begins_with("test_") and resource is GDScript:
			suites.append(resource)

	for suite: GDScript in suites:
		await _run_suite(suite)

	await physics_frame  # Autoloads get at least one full physics and idle frame.
	await process_frame
	if _new_errors() > 0:
		_fail("frame loop: engine error logged outside a test")
	if passed == 0:
		_fail("no test passed")
	print(passed, " passed, ", failures, " failed")
	quit(1 if failures > 0 else 0)


func _run_suite(script: GDScript) -> void:
	if script.is_abstract():
		return
	var tests: Dictionary[String, bool] = {}  # Overridden methods are listed once per class.
	for method: Dictionary in script.get_script_method_list():
		var method_name: String = method["name"]
		if method_name.begins_with("test_"):
			tests[method_name] = true
	if tests.is_empty():
		_fail(script.resource_path + ": no test_* method")
	for test: String in tests:
		var problem: String = await _run_test(script, test)
		if problem.is_empty():
			passed += 1
		else:
			_fail(script.resource_path.get_file() + " " + test + ": " + problem)


func _run_test(script: GDScript, test: String) -> String:
	var orphans: int = _orphans()
	var children: Array[Node] = root.get_children()
	var suite: Object = script.new(self)
	if suite == null:
		return "the suite could not be created with new(scene_tree)"
	var result: Variant = await suite.call(test)
	if is_instance_valid(suite) and not suite is RefCounted:
		suite.free()
	suite = null
	for child: Node in root.get_children():
		if child not in children:
			child.free()
	if _orphans() > orphans:
		await process_frame  # Nodes freed with queue_free() go now.
	if _new_errors() > 0:
		return "engine error logged"
	if not (result is bool and result):
		return "returned " + str(result) + ", not true"
	if _orphans() > orphans:
		return "leaked " + str(_orphans() - orphans) + " orphan node(s)"
	return ""


func _problem(path: String, resource: Resource) -> String:
	if resource == null:
		return "did not load"
	if resource is GDScript:
		var script: GDScript = resource
		return "" if script.is_abstract() or script.can_instantiate() else "cannot be instantiated"
	if resource is PackedScene:
		return _scene_problem(resource)
	# Shaders compile on first use, not on load. Asking for the RID forces it, even headless.
	var shader: Shader = resource as Shader
	if resource is ShaderMaterial:
		shader = (resource as ShaderMaterial).shader
	if shader != null:
		shader.get_rid()
	elif path.ends_with(".gdshader"):
		return "is not a shader"
	return ""


func _scene_problem(scene: PackedScene) -> String:
	# Godot swaps an unknown type for a plain Node, so compare the saved types with the real classes.
	var state: SceneState = scene.get_state()
	for index: int in state.get_node_count():
		var type: StringName = state.get_node_type(index)
		if not type.is_empty() and not ClassDB.class_exists(type):
			return "unknown node type " + type
	var node: Node = scene.instantiate() if scene.can_instantiate() else null
	if node == null:
		return "could not be instantiated"
	node.free()
	return ""


func _files(folder: String) -> PackedStringArray:
	var found: PackedStringArray = []
	if FileAccess.file_exists(folder.path_join(".gdignore")):
		return found
	for file: String in DirAccess.get_files_at(folder):
		if file.get_extension() in ["gd", "tscn", "tres", "gdshader"]:
			found.append(folder.path_join(file))
	for sub: String in DirAccess.get_directories_at(folder):
		if not sub.begins_with("."):
			found.append_array(_files(folder.path_join(sub)))
	return found


func _orphans() -> int:
	return int(Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT))


func _new_errors() -> int:
	var fresh: int = errors.count - errors_seen
	errors_seen = errors.count
	return fresh


func _fail(message: String) -> void:
	printerr("FAIL ", message)
	failures += 1
