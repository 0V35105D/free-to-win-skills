# UVs, materials and baking

## UVs and texel density

`px_per_m = texture_px * sqrt(uv_area / world_area)`

Example: a 0.8 m cube with the default unwrap uses 0.375 of a 2048 px texture over 3.84 m2, so
`2048 * sqrt(0.375 / 3.84) = 640 px/m`.

- Keep density within a factor of two across one asset and between neighbours. Uneven density is easier to see
  than low density.
- Hide UV cuts at hard edges, undersides and material changes. Every hard shading edge needs a UV cut there.
- Leave 8 px between islands at 1K and 16 px at 2K. Straighten cylinders and trims.
- Overlap only on purpose (mirrored or repeated parts), and never where a bake or lightmap needs its own space.
- Kits: put repeating edges on one shared trim sheet instead of giving each module its own texture.

## PBR values

Blender's Python colours and glTF factors are **linear**. The hex column is the same colour in sRGB, for
painting in an image editor. Mixing them up is why metals look washed out.

| Metal (metallic 1) | Linear RGB | sRGB | Roughness |
| --- | --- | --- | --- |
| Iron | 0.560, 0.570, 0.580 | `#C5C7C8` | 0.5 |
| Gold | 1.000, 0.766, 0.336 | `#FFE39D` | 0.3 |
| Copper | 0.955, 0.637, 0.538 | `#FAD1C2` | 0.35 |
| Aluminium | 0.913, 0.921, 0.925 | `#F5F6F6` | 0.4 |

| Non-metal (metallic 0) | Linear RGB | sRGB | Roughness |
| --- | --- | --- | --- |
| Concrete | 0.510, 0.510, 0.510 | `#BDBDBD` | 0.9 |
| Brick | 0.262, 0.095, 0.061 | `#8C5746` | 0.85 |
| Oak | 0.553, 0.359, 0.192 | `#C4A279` | 0.6 |
| Rubber | 0.021, 0.021, 0.021 | `#282828` | 0.8 |
| White plastic | 0.733, 0.733, 0.733 | `#DEDEDE` | 0.45 |

- Metallic is 0 or 1. Values between belong only to thin transitions. Rust and paint are non-metals.
- Vary roughness before colour. It is what reads as wear.
- Keep light and shadow out of base colour unless the style is hand-painted.

## Textures and colour space

| Map | Colour space | Name |
| --- | --- | --- |
| Base colour, emission | sRGB | `T_Crate_BC`, `T_Crate_E` |
| ORM (R occlusion, G roughness, B metallic) | **Non-Color** | `T_Crate_ORM` |
| Normal (OpenGL, +Y) | **Non-Color** | `T_Crate_N` |

Wire ORM through Separate Color: Green to Roughness, Blue to Metallic. Occlusion has no Principled input. The
exporter reads it only from a node group named exactly `glTF Material Output`:

```python
image.colorspace_settings.name = "Non-Color"
tree = bpy.data.node_groups.get("glTF Material Output")
if tree is None:
    tree = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
    tree.interface.new_socket("Occlusion", socket_type="NodeSocketFloat")
group = nodes.new("ShaderNodeGroup")
group.node_tree = tree
links.new(separate.outputs["Red"], group.inputs["Occlusion"])
```

Procedural nodes (noise, ramps, most mixes) do not survive export. Bake them.

## Baking high to low

1. Low mesh: final triangulation, UVs unwrapped, scale applied. High mesh: same place, same scale.
2. Split parts that touch, or bake them exploded, so rays do not hit the neighbour.
3. Bake with Cycles, `use_selected_to_active`, and a cage: `cage_extrusion` 0.01 m for small props up to
   0.05 m for characters. Use the smallest value with no missing patches.
4. Margin at least 16 px, or 32 px at 4K. Less shows as lines once mipmaps blend the islands.
5. Save each image to disk. Unsaved pixels never reach the GLB.
6. Render the low mesh with the baked maps and compare it with the high one from the same camera.

| Problem | Likely cause |
| --- | --- |
| Dark or missing patches | cage too small, or parts overlap |
| Skewed details | cage too large; add support loops on the low mesh |
| Lines along UV borders | margin too small, or a hard edge without a UV cut |
| Lighting looks inverted | green channel flipped (DirectX map), or the map is not Non-Color |

Scans: fix scale and holes, retopologize, then bake. Remove baked-in light from the colour map. Never put the
raw scan in the game.
