extends SceneTree
## Starts the main scene paused, driven by command files. Debug builds only; never an autoload, never exported.
## godot --headless --fixed-fps 60 --path game --script res://debug/boot.gd -- --agent-dir=/abs/fresh/folder

const AgentBridge: GDScript = preload("res://debug/agent_bridge.gd")


func _initialize() -> void:
	var problem: String = _start()
	if not problem.is_empty():
		printerr("FAIL boot: ", problem)
		quit(1)


func _start() -> String:
	if not OS.is_debug_build():
		return "debug builds only"
	var agent_dir: String = ""
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with("--agent-dir="):
			agent_dir = arg.trim_prefix("--agent-dir=")
	if not agent_dir.is_absolute_path() or agent_dir.contains("://"):
		return "pass -- --agent-dir=<absolute path>"

	paused = true
	var bridge: Node = AgentBridge.new()
	var problem: String = bridge.call("open", agent_dir)
	if not problem.is_empty():
		bridge.free()
		return problem
	root.add_child(bridge)
	var scene: String = ProjectSettings.get_setting("application/run/main_scene")
	if change_scene_to_file(scene) != OK:
		return "could not start the main scene '" + scene + "'"
	return ""
