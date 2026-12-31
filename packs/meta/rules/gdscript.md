---
paths: ["**/*.gd"]
---

# GDScript Rules (Godot 4.8)

- Strict typing is mandatory (`untyped_declaration=2` in `project.godot`). Type variables, parameters, return types, and loop variables over untyped containers.
- Typed method overrides require an explicit return type and a `return` on every branch.
- Abstract scripts (`@abstract`) fail `can_instantiate()`; test runners must accept `script.is_abstract() or script.can_instantiate()`.
- Do not rely on `godot --check-only` for scripts referencing autoloads; use `scripts/check.sh` or `gd_check.gd` (when installed).
- Prefer `JSON.new().parse()` over `JSON.parse_string()` when invalid input is possible (`parse_string()` logs an engine error).
- With default async navigation settings, paths can stay stale after a bake even with `map_force_update()`; turn off both `*_use_async_iterations` flags when immediate paths are required.
- Always pass `--` before user arguments; engine flags like `--fixed-fps` are ignored after `--`.
