# Modelling and the Godot import contract

## Passes

1. **Silhouette:** 3-7 primary masses at final size. If a flat-colour render is unreadable at gameplay
   distance, change the masses. Do not add detail.
2. **Breakup:** steps, recesses, ribs, chamfers. This is what stops an object looking like a box.
3. **Detail:** only what the player can see. Reuse small parts, and drop them from LOD1 on.

Delete faces nobody can see. Spend triangles on the outline first, then on curves that catch light.

## Modifier order

`Mirror -> Array -> Solidify -> Boolean -> Bevel -> Weighted Normal`

| Step | Settings that work |
| --- | --- |
| Boolean | `solver = 'EXACT'`; cutter closed, scale applied, poking out past the target on every side |
| Bevel | after the Boolean, or the cut has sharp edges; limit by angle or weight; 2-3 segments for a hard-surface panel (1-5 mm), 1 for a chamfer |
| Weighted Normal | last, `keep_sharp = True`; faces shaded smooth |

- Join several cutters into one before cutting. One Boolean is cleaner than ten.
- Hide cutters from render (`hide_render = True`). The Boolean still works and the cutter is not exported.
- Shade by angle with `bpy.ops.object.shade_smooth_by_angle()` or explicit sharp edges. The old mesh-level
  Auto Smooth setting no longer exists; scripts that set `use_auto_smooth` fail.
- Boolean n-gons are fine on flat static faces. They are not fine on anything that bends.
- Subdivision needs clean quads with support loops. Never put it on a Boolean result.

## Kits and pivots

- Choose one grid (for example 2 m walls, 0.25 m detail) and keep every module on it.
- Put the pivot where the piece is placed: floor contact, wall corner, hinge, grip.
- Export pieces separately and instance them in Godot. Instances are cheap there; a merged room is not.
- Collection and Geometry Nodes instances are not measured, so the validator refuses them. Realize them first.

## Budgets and LODs

`tools/art3d/budgets.json` holds the limits. Within them, a hero object deserves the top of the range and
background clutter the bottom tenth.

- Godot builds its own LODs on import (`meshes/generate_lods`). Start there.
- Hand-made LODs (`SM_Rock_LOD0`, `SM_Rock_LOD1`) are for silhouettes the automatic ones break. Godot gives
  `_LODn` names **no** meaning: every level is drawn at once until you set `visibility_range_begin` and
  `visibility_range_end` on each one.
- Each level must stay under its ratio in the budget. Compare outlines at the switch distance, not close up.
- Decimate: `DISSOLVE` for flat hard surfaces, `COLLAPSE` for organic shapes. Check UV borders afterwards.

## Collision

| Object | Proxy |
| --- | --- |
| Crate, wall, door | one box |
| Chair, table | box per part that matters |
| Stairs | a ramp, unless steps matter to gameplay |
| Vehicle, large rock | 3-8 convex pieces |
| Terrain, building shell | one simplified `-colonly` mesh |
| Character | none; use a capsule in the Godot scene |

Proxies are closed, simple and scale 1. A dynamic body needs convex shapes; concave ones only work when static.

## Names Godot 4.8 acts on

Case is ignored, and so are trailing digits, dots, underscores and spaces: `_Wheel.001` still counts. The
separator can be `-`, `_` or `$`, and `$name` counts anywhere in the name.

| Suffix | Result in Godot | Web export |
| --- | --- | --- |
| `-convcolonly` | `StaticBody3D` with a convex shape, no visible mesh | removed |
| `-colonly` | `StaticBody3D` with the exact triangle mesh, no visible mesh | removed |
| `-convcol`, `-col` | visible mesh plus a body (convex, exact) | kept, suffix removed |
| `-occ`, `-occonly` | occluder with, without the visible mesh | kept, removed |
| `-navmesh` | `NavigationRegion3D`, mesh hidden | removed |
| `-noimp` | not imported | removed |
| `-rigid` | `RigidBody3D` | kept, suffix removed |
| `-vehicle`, `-wheel` | `VehicleBody3D`, `VehicleWheel3D` | kept, suffix removed |

- `col`, `convcol` and `occ` also work on the **mesh data** name, so rename the data as well as the object.
- On materials, `-alpha` turns on transparency and `-vcol` uses vertex colours. `MAT_Leaf_alpha` triggers it too.
- Unreal and Unity prefixes (`UCX_`, `COL_`) do nothing in Godot.
- Declare intended suffixes: `obj["godot_suffix"] = "convcolonly"`. If a rename later loses the suffix, the
  validator reports it instead of letting the proxy show up in the game.

`godot --headless --import` exits `0` even when an asset failed. Check for `valid=false` in the `.import` file;
`run_art3d.py export --godot godot` does this in a throwaway project.
