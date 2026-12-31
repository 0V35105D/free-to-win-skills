---
name: game-art-3d
description: 3D mesh and GLB work in headless Blender for Godot or web - low-poly modelling, retopology, rig, UV, ORM, LOD, collision proxy, style match, QA renders and export.
---

# 3D Art (Class 0: local Blender, $0)

Build in `bpy` scripts, then let `tools/art3d/` judge the result. Needs Blender 5.3 and, for the import
check, Godot 4.8. Contact sheets need Pillow in the system Python.

## Workflow

1. **Brief.** Write down: profile (`prop`, `character`, `env`, `vehicle`), size in metres, camera distance,
   style (see [look-and-style](references/look-and-style.md)), target (`godot` or `web`), and whether it moves.
2. **Block out** at real scale next to a 1.8 m reference. Render, and fix the silhouette before any detail.
3. **Build** with [modeling](references/modeling.md). For people and creatures use
   [characters](references/characters.md). For UVs, bakes and materials use [surfacing](references/surfacing.md).
4. **Validate** after every phase, not only at the end.
5. **Render** and open `contact_sheet.png` yourself. Pictures are evidence; the script gives no art verdict.
6. **Export** with the Godot import check, then place the asset in the game and look at it there.

## Commands

```bash
python3 tools/art3d/run_art3d.py validate crate.blend --profile prop --report build/crate.json
python3 tools/art3d/run_art3d.py render   crate.blend --out build/crate_qa
python3 tools/art3d/run_art3d.py export   crate.blend --profile prop --target godot \
    --out game/assets/crate.glb --report build/crate.export.json --godot godot
python3 tools/art3d/run_art3d.py export   crate.blend --profile prop --target web \
    --out web/public/crate.glb --report build/crate.web.json
python3 tools/art3d/run_art3d.py check-glb downloaded.glb --target godot
```

Run your own build scripts with the same flags the wrapper uses, so a Python error cannot look like success:

```bash
blender --background --factory-startup --disable-autoexec --python-exit-code 3 --python build_crate.py
```

| Exit | Verdict | Do |
| --- | --- | --- |
| 0 | `SHIP` | continue |
| 10 | `SHIP_WITH_NOTES` | read each note; fix it or tell the user why it stays |
| 20 | `NO_SHIP` | fix the errors; export writes no GLB |
| 3 | crash | read the log; nothing was checked |

A missing or mismatched report is `NO_SHIP`. The source file is never saved over.

## What the validator decides

Limits live in `tools/art3d/budgets.json`: above `target` is a note, above `max` is an
error. Change the profile there for a project-wide limit; do not argue with one report.

- **Errors:** unapplied scale, flipped or inside-out faces, edges with three or more faces, textured mesh
  without UVs, data maps that are not Non-Color, more than 4 bone weights, unweighted vertices, several root
  bones, a character rig without the humanoid bones, unrealized instances, undeclared Godot suffixes.
- **Notes:** over target, texel density outside the range, loose or duplicate geometry, `.001` names, an ORM
  map whose AO never reaches the GLB.
- **Not checked:** UV overlap, bake quality, deformation, art. Use the renders and a pose test for those.

Creature rigs: add `--non-humanoid`.

## Rules that prevent most rework

- 1 unit = 1 m. Apply scale before booleans, rigging and export.
- Godot reads names. `SM_Car_Wheel` becomes a `VehicleWheel3D`, because case, `_`, `-` and trailing digits all
  count. Rename it to `SM_Car_WheelMesh`, or declare an intended suffix with the custom property
  `godot_suffix` (for example `convcolonly`) or `--declare NAME`.
- Collision is a separate simple mesh named `<Asset>-convcolonly`. The web export removes it.
- Cutters and reference meshes: disable them for render (`hide_render`) and they are neither checked nor exported.
- Draco stays off. Godot 4.8 cannot import it, and `--import` still exits `0`.
- Generated or downloaded meshes start at step 4 like anything else. Record their source and licence.
- Paid generators are Class 1 and never belong in this skill.

## References

Start at [references/INDEX.md](references/INDEX.md). Load one file for the job at hand.
