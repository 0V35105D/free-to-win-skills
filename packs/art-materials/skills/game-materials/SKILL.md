---
name: game-materials
description: Procedural PBR materials in Material Maker for Godot 4.8 and Three.js - .ptex graphs, ORM/normal bakes, tileable textures, recipe pool, and tutorial video ingestion.
---

# Procedural Materials (Class 0: local Material Maker 1.8, $0)

Author, validate, and GPU-bake tileable PBR `.ptex` graphs with `tools/materials/materials.py` (stdlib core; Pillow only for QA sheets and WebP). Use Material Maker for **surface materials** (plastic, wood, cardboard, rubber, fabric, stone, metal). Put stickers, text, warning stripes, and faceplates in `game-art-2d` instead.

## Workflow

1. **Check environment:** `python3 tools/materials/materials.py doctor --json`
2. **Start from a recipe** (or inspect node schemas before building custom graphs):
   - `python3 tools/materials/materials.py recipe list --json`
   - `python3 tools/materials/materials.py recipe instantiate toy_plastic build/toy.ptex --set albedo_col.gradient="0:#2b6cb0;1:#4299e1"`
   - `python3 tools/materials/materials.py catalog search bricks --json`
   - `python3 tools/materials/materials.py catalog inspect bricks3 --json`
3. **Edit & validate `.ptex`:**
   - `python3 tools/materials/materials.py graph info build/toy.ptex --json`
   - `python3 tools/materials/materials.py graph apply build/toy.ptex ops.json --json` runs a list of edits in one all-or-nothing step; see [recipe-authoring](references/recipe-authoring.md)
   - `python3 tools/materials/materials.py graph validate build/toy.ptex --json`
4. **Bake & inspect QA sheets:**
   - `python3 tools/materials/materials.py bake build/toy.ptex --out build/toy_maps --target all --size 1024 --qa --godot godot --json`
   - Open `build/toy_maps/qa/contact_sheet.png` (judge the unlit albedo tile first for value, hue, and saturation, then check normal, split ORM R=AO / G=Rough / B=Metal, and the approximate lit preview) and `build/toy_maps/qa/tile_2x2.png` (tiling edges).
   - `python3 tools/materials/materials.py qa compare build/old_maps build/toy_maps --out build/compare.png` renders two bakes side by side with a lit preview.
5. **Check report integrity** when handing assets across steps:
   - `python3 tools/materials/materials.py qa check-report build/toy_maps/export_report.json --source build/toy.ptex`

## Targets & Exit Codes

One `.ptex` bakes cleanly across all three engines with identical ORM packing (R=AO, G=Roughness, B=Metallic) and OpenGL `+Y` normals:

| Target | Outputs |
| --- | --- |
| `godot` | `<name>_albedo/orm/normal.png` + Godot 4.8 `format=3` `ORMMaterial3D` `.tres` (`type="Texture2D"`) |
| `web` | `<name>_albedo/orm/normal.png` (or `.webp` with `--webp`) + `<name>.material.json` for Three.js `MeshStandardMaterial` |
| `blender` | `T_<Name>_BC.png`, `T_<Name>_ORM.png`, `T_<Name>_N.png` + `.blender.json` (`sRGB` / `Non-Color`) |
| `all` | `godot/`, `web/`, and `blender/` subdirectories + `export_report.json` |

| Exit | Meaning | Action |
| --- | --- | --- |
| `0` | `SHIP` / OK | Proceed |
| `10` | `SHIP_WITH_NOTES` | Review each note (`ORPHAN_NODE`, `MID_METALLIC_SCALAR`, `FLAT_NORMAL_MAP`, ...) |
| `20` | `NO_SHIP` | Fix errors; baking is blocked on invalid graphs |
| `3` | Backend crash | Check stderr log tail (missing binary, timeout, GPU error) |
| `1` / `2` | Tool error / bad args | Fix inputs or flags |

## Ingesting Tutorial Videos

When the user supplies a **local** Material Maker tutorial video (plus optional `.vtt`/`.srt`/`.txt` transcript), follow [video-ingest](references/video-ingest.md):

```bash
python3 tools/materials/materials.py ingest extract tutorial.mp4 --out build/ingest_tut --json
python3 tools/materials/materials.py ingest frame tutorial.mp4 --at 94.5 --out build/zoom_node.png
python3 tools/materials/materials.py ingest frames tutorial.mp4 --at 94.5,120,151 --out build/zoom --montage
```

Never pass remote URLs to `ingest` (Class 0 local files only). After building and GPU-baking the recipe with `--qa`, save it to the **Project Pool** (`art/materials/pool/`, safe from `.ftw-lock.json` drift) with `recipe add` and `tips add`.

To promote proven entries into Free to Win's **Suite Pool** (`tools/materials/recipe_pool/`), run inside the `free-to-win-skills` source repository (suite writes via `recipe promote`, `tips promote`, `ingest sync-docs`, or `--suite` are refused inside installed game projects):
- `recipe promote <id> --from-pool <project>/art/materials/pool` promotes a recipe into the Suite Pool.
- `tips promote <id> --from-pool <project>/art/materials/pool` promotes a tip into the Suite Pool and automatically syncs `references/tips.md`.

## Rules

- Keep metallic values binary (`0.0` dielectric / `1.0` bare conductor), except crisp masked transitions.
- Never use Material Maker's `-t` flag directly (Godot consumes `-t` as `--always-on-top`).
- Never store `website:<id>` remote references in `.ptex` graphs or personal paths/emails in pool metadata.
- Paid texture generators are Class 1 and never belong in this skill.

## References

Start at [references/INDEX.md](references/INDEX.md). Load only the reference needed for the task.
