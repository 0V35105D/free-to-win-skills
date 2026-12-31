---
paths: ["**/*.tscn", "**/*.tres", "**/*.gdshader", "**/project.godot"]
---

# Godot Scene, Resource & Shader Rules (4.8)

- Never invent a `uid://` string, reuse an existing node/subresource `id`, or copy `unique_id` values by hand.
- Move a script's `.uid` sidecar together with the script whenever renaming or relocating it.
- Do not hand-edit encoded tile data inside `TileMapLayer` (`tile_map_data`); rebuild it via editor or export script.
- After any manual `.tscn`/`.tres`/`.gdshader` edit, re-import and run `scripts/check.sh` (when installed) — `--import` can exit `0` despite `valid=false` in `.import` files.
- Do not register debug runtime bridges in `project.godot` autoloads; use `--script res://debug/boot.gd` and exclude `debug/*` from release exports.
- Use `TileMapLayer` (one node per layer), not deprecated `TileMap`.
