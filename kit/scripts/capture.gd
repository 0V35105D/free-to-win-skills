extends SceneTree
## Shows a scene for some frames, saves the window's pixels and prints one line for capture.sh:
## FTW_CAPTURE_OK <path> <width>x<height> <non_blank>. Start it through capture.sh, not by hand.


func _initialize() -> void:
	var problem: String = await _capture()
	if not problem.is_empty():
		printerr("FTW_CAPTURE_FAIL ", problem)
	quit(0 if problem.is_empty() else 1)


func _capture() -> String:
	var options: Dictionary[String, String] = {"scene": "", "out": "", "frames": ""}
	for arg: String in OS.get_cmdline_user_args():
		options[arg.get_slice("=", 0).trim_prefix("--")] = arg.substr(arg.find("=") + 1)
	if DisplayServer.get_name() == "headless":
		return "--headless draws nothing, use scripts/capture.sh"
	var scene: String = options["scene"]
	if scene.is_empty():
		scene = ProjectSettings.get_setting("application/run/main_scene")
	if change_scene_to_file(scene) != OK:
		return "could not open the scene '" + scene + "'"
	for frame: int in int(options["frames"]):
		await process_frame
	await RenderingServer.frame_post_draw

	var image: Image = root.get_texture().get_image()
	if _is_blank(image):
		return "the frame is blank: every pixel has the same colour"
	if image.save_png(options["out"]) != OK:
		return "could not write " + options["out"]
	print("FTW_CAPTURE_OK %s %dx%d %s" % [options["out"], image.get_width(), image.get_height(), true])
	return ""


## Blank means no channel of any pixel differs from the first pixel by more than dithering would.
func _is_blank(image: Image) -> bool:
	image.convert(Image.FORMAT_RGB8)
	var bytes: PackedByteArray = image.get_data()
	for index: int in bytes.size():
		if absi(bytes[index] - bytes[index % 3]) > 2:
			return false
	return true
