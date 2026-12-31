# Recipe Authoring & Engine Parity

## Surface vs Decal Boundary

- **Use `game-materials` (Material Maker):** repeating tileable PBR surfaces (plastic, wood grain, kraft cardboard, porous rubber, paper fibers, woven cloth, glazed tiles, drywall, brick, painted metal wear).
- **Use `game-art-2d` (SVG/Canvas/Pillow):** crisp stickers, logos, reload instruction cards, hazard stripes, printed labels, and console faceplates.

## Starter Graph Conventions

1. Start every `.ptex` with `graph new` or `recipe instantiate <id> <out.ptex> --set ...`.
2. Wire PBR sockets using `graph wire-pbr` (`albedo`, `metallic`, `roughness`, `emission`, `normal`, `ao`, `depth` or `height`, `opacity`, `sss`). `depth` expects white = deep and is wired as is; `height` expects white = raised and auto-inserts an `invert` node, so parallax/displacement matches `normal_map2`.
   `wire-pbr metallic=...` also promotes a zero `metallic` scalar to `1.0`, because the scalar multiplies the texture.
3. Use `fill` companion nodes (`fill_to_random_grey2`, `fill_to_random_color2`) when feeding from `bricks3` port `1` or `2`.
4. Keep `normal_map2.size` and `occlusion2.param0` aligned to your target bake exponent (`8`=256, `9`=512, `10`=1024, `11`=2048).
5. Run `graph layout` and `graph validate` before every bake.

## Editing Graphs From the CLI

`graph connect` and `graph disconnect` accept a port index or a port name from `catalog inspect`. A bad node, name, or index is refused and the file stays unchanged.

```bash
python3 tools/materials/materials.py graph add-node build/m.ptex fbm2 --name grain --seed 1804289383
python3 tools/materials/materials.py graph connect build/m.ptex grain:out0 mix:s1
python3 tools/materials/materials.py graph disconnect build/m.ptex mix s1 --from-node grain
python3 tools/materials/materials.py graph apply build/m.ptex ops.json --json
```

`disconnect` fails if no link matches. `--from-port` needs `--from-node`.

Prefer `graph apply` for more than a few edits. It reads a list, or `{"ops": [...]}`, from a file or from stdin (`-`). If one operation fails, the `.ptex` is not written and the error names the operation:

```json
[
  {"op": "add_node", "type": "fbm2", "name": "grain", "seed": 1804289383, "params": {"scale_x": 8}},
  {"op": "add_node", "type": "colorize", "name": "col", "params": {"gradient": "0:#3b2a1e;1:#8c6a4a"}},
  {"op": "connect", "from": "grain", "from_port": 0, "to": "col", "to_port": 0},
  {"op": "set", "node": "grain", "param": "persistence", "value": 0.6},
  {"op": "wire_pbr", "mapping": {"albedo": "col", "roughness": "grain"}},
  {"op": "layout"}
]
```

The other operations are `remove_node` (`name`) and `disconnect` (`to`, `to_port`, optional `from`, `from_port`).

## Node Semantics That Are Easy to Get Wrong

- **`blend`:** input 0 (`s1`) is the **foreground**, input 1 (`s2`) the background, input 2 (`a`) the mask. `amount` is the weight of input 0, so in Normal mode `amount=0.18` shows 18% of input 0 and 82% of input 1.
- **`blend2`:** input 0 (`b`) is the **background**. Layers and masks follow in pairs (`l1`, `a1`, `l2`, `a2`, ...), each with its own `amount1`, `blend_type1`, and so on. Swap the first two links when you replace `blend` with `blend2`.
- **`transform2` maps:** each map input is centered on 0.5. A value of `0..1` becomes `-1..+1` and multiplies its slider, so `0.5` means no translation or rotation, and `0` means the full negative amount. The scale maps work the same way, so `0.5` gives a scale of zero. An unconnected map counts as `1.0`.
- **`tiler_advanced` maps:** unlike `transform2`, they are not centered: the raw value multiplies its slider, so `0` means no movement and negative values reverse it. Each map is read once per stamp, at the cell center, so stamps stay rigid.
- **Seeds:** the seed is the node's `seed_int`, not a parameter. Set it with `graph add-node --seed <int>` or `graph set <ptex> node.seed=<int>`. Use large integers (up to `4294967295`): Material Maker scales the seed down by a large factor, so `0`, `1`, and `5` bake the same pattern.
- **Curves:** `tonality.curve` and `bevel.bevel` accept a preset name: `linear`, `ease_out`, `ease_in`, `ease_in_out`, or `step` (for example `graph set m.ptex tone.curve=ease_out`).

## PBR Value Targets

| Surface | Metallic | Roughness Range | Notes |
| --- | --- | --- | --- |
| Injection-molded plastic | `0.0` | `0.18–0.42` | Break up gloss slightly with fine noise |
| Matte plastic | `0.0` | `0.55–0.75` | Shift the whole roughness gradient up; see tip `plastic-gloss-to-matte-shift` |
| Natural hardwood / blocks | `0.0` | `0.50–0.78` | Anisotropic grain warped by low-freq Perlin |
| Corrugated cardboard | `0.0` | `0.78–0.94` | Matte fibrous height + subtle rib flutes |
| Porous rubber / eraser | `0.0` | `0.72–0.90` | Fine Voronoi pores + dusty roughness breakup |
| Paper sheet | `0.0` | `0.80–0.95` | Low normal strength, very soft pulp noise |
| Book cloth / fabric | `0.0` | `0.75–0.94` | `weave2` height fed into normal + AO |
| Glazed ceramic tile | `0.0` | `0.14–0.22` tile, `0.72–0.85` grout | Invert tile mask smoothly into roughness |
| Painted metal w/ wear | `0.0` paint / `1.0` bare | `0.40–0.55` paint / `0.28–0.38` bare | Binary `tones_step` mask feeds metallic + albedo |
| Emissive screen / LED | `0.0` | `0.08–0.25` glass, `0.40–0.60` diffuser | Near-black albedo; wire color to `emission`, black where unlit; set brightness with `Material.emission_energy` |

### Albedo (Base Color) Calibration

- Material Maker `colorize` and `uniform` `0..1` color stops export as **sRGB**, not linear reflectance.
- Dielectric base colors normally stay roughly within sRGB `30–243` (`#1e1e1e–#f3f3f3`), except near-black emissive screens and neutral near-white engine-tintable materials. Use restrained saturation for grounded realism and higher saturation for stylized or toy surfaces.
- Bare conductors have no diffuse reflectance—their albedo is their F0 specular tint. Start iron/steel near sRGB `#c5c7c8` (linear `~0.57`) and make bare metal dull with higher roughness rather than darkening albedo into mid-grey.
- Work in this order: build height/pattern masks, calibrate each zone's flat base color on the unlit albedo, drive albedo/roughness/metallic from shared zone masks, then add surface wear in roughness before darkening albedo. Avoid painting heavy shadows or AO into albedo when an `ao` map is wired. See tips `base-color-unlit-first` and `roughness-drives-material-read`.

## ORM Packing & Color Spaces

All targets share `R = Occlusion`, `G = Roughness`, `B = Metallic` and OpenGL `+Y` normal orientation:

- **Godot 4.8 (`ORMMaterial3D` `.tres`):** generated as `format=3` (scalar-only materials with no ORM map emit `StandardMaterial3D` instead, so metallic/roughness scalars survive a Godot save/reload), `type="Texture2D"`, quoted `id="1"`. Pass `--res-prefix res://assets/materials/<name>` when exporting directly inside a Godot project.
- **Three.js (`MeshStandardMaterial`):** `<name>.material.json` sets `aoMap`, `roughnessMap`, and `metalnessMap` to the single `<name>_orm` texture, with scalar `roughness: 1.0` and `metalness: 1.0` so the texture drives both channels accurately. Always load `albedo`/`emission` as `SRGBColorSpace` and `normal`/`orm` as `NoColorSpace`.
- **Blender (`surfacing.md`):** outputs `T_<Name>_BC.png` (`sRGB`), `T_<Name>_ORM.png` (`Non-Color`), and `T_<Name>_N.png` (`Non-Color`).

## Comparing Two Bakes

After changing a graph, bake it to a new directory and compare it with the previous bake:

```bash
python3 tools/materials/materials.py qa compare build/v1_maps build/v2_maps \
    --out build/compare.png --before-label v1 --after-label v2 --json
```

The sheet has one row per bake: albedo, normal, AO, roughness, height, and a lit preview. The JSON reports the mean normal tilt and the number of isolated black pixels for each bake. A tilt above 35 degrees usually means the normal strength is too high.

## Parameter Overrides & Pool Storage

Parameter-override CLI syntax differs by subcommand:
- `recipe instantiate <recipe_id> <out.ptex> --set node_name.param_name=value` — repeatable `--set` flag with qualified `node_name.param_name=value`.
- `graph set <ptex> node_name.param_name=value [...]` — positional `node_name.param_name=value` arguments (no `--set` flag).
- `graph add-node <ptex> <node_type> --name <name> --set param_name=value` — repeatable `--set` flag with unqualified `param_name=value` for the new node.

Value formats:
- Colors: `#RRGGBB`, `#RRGGBBAA`, `r,g,b[,a]`, or JSON dict.
- Gradients: `0.0:#6b3b2d;0.5:#8c5746;1.0:#a66a55` or JSON dict.
- Sizes: log2 exponent `7..12` or pixel power-of-two `128..4096`.
- Put project-specific variants in `art/materials/pool/` (Project Pool) so `.ftw-lock.json` stays clean.
