# Specs for code-drawn art

Up: [INDEX.md](INDEX.md). Pixels, y down. Unknown fields are errors. The full field list is in
`tools/art2d/schemas/pixelspec.v1.json` and `autotile.v1.json`.

## A character

```json
{
  "schema": "art2d.pixelspec.v1", "name": "hero", "canvas": [32, 32], "anchor": [16, 31],
  "palette": {"k": "#1a1c2c", "s": "#f2c8a0", "h": "#7a3b2e", "t": "#3b5dc9", "T": "#29366f",
              "l": "#5d6b8a", "L": "#3a4460", "w": "#f4f4f4", "o": "#ffcd75"},
  "variants": {"red": {"t": "#b13e53", "T": "#5d275d"}},
  "outline": {"fill": "k"},
  "layers": [
    {"name": "torso", "z": 2, "shapes": [
      {"kind": "rect", "box": [13, 13, 6, 5], "fill": "t"},
      {"kind": "rect", "box": [13, 18, 6, 3], "fill": "T"}]},
    {"name": "head", "z": 3, "origin": [12, 4], "rows": [
      ".hhhhhh.",
      "hhhhhhhh",
      "hhhhssss",
      "hhsssksk",
      "hhssssss",
      ".hssssss",
      "..sssss."]}],
  "limbs": [
    {"name": "leg-far", "z": 0, "root": [15, 20], "lengths": [5, 5.5], "fill": "L", "phase": 0.5},
    {"name": "leg-near", "z": 1, "root": [17, 20], "lengths": [5, 5.5], "fill": "l"},
    {"name": "arm", "z": 4, "kind": "arm", "root": [16, 14], "lengths": [4, 3], "fill": "s", "phase": 0.5}],
  "frames": [
    {"name": "idle", "limbs": {"leg-far": {"foot": [15, 29]}, "leg-near": {"foot": [17, 29]}}},
    {"name": "idle-low", "layers": {"head": {"dy": 1}},
     "limbs": {"leg-far": {"foot": [15, 29]}, "leg-near": {"foot": [17, 29]}}}],
  "clips": {
    "idle": {"frames": ["idle", "idle-low"], "durationMs": [400, 300], "loop": "pingpong"},
    "walk": {"gait": {"frames": 8, "stride": 9, "lift": 3}, "durationMs": 80,
             "events": [{"frame": 0, "name": "step"}, {"frame": 4, "name": "step"}]},
    "hit": {"fx": {"kind": "burst", "frames": 5, "radius": 13, "ramp": ["w", "o"]},
            "durationMs": 50, "loop": "once"}}
}
```

- **Palette:** one character per colour; `.` and space are empty. Six to twelve colours suit a 32 px sprite. Shade a
  material with two or three steps and shift the hue, not only the brightness.
- **Layers:** `rows` for faces and detail, `shapes` (`rect`, `ellipse`, `polygon`, `line`) for bodies. Higher `z` is in
  front. `outline` runs last around the whole figure. Anything that would leave the canvas is an error, so leave 1 px
  for the outline.
- **Frames** change named layers (`dx`, `dy`, `rows`, `mirror`, `hidden`) and limbs (`foot` target or two `angles`).
  Put rows you reuse in `poses` and name them: `"rows": "blink"`.
- **Clips** take exactly one of `frames`, `gait` or `fx`. `loop` is `once`, `cycle` (default) or `pingpong`.
- **Variants** only swap colours, so one set of clips serves every team or enemy tier.

### Walk cycles

`gait` holds the planted foot on the anchor's y and slides it back at a constant speed, so the ground contact does not
drift. For no foot sliding in the game, move at `2 * stride / (frames * durationMs)` pixels per millisecond: the walk
above covers 18 px in 640 ms, about 28 px/s.

Standing frames need the same sole or the figure hops by a pixel when it starts to walk. The sole is the anchor's y minus
half the limb width, minus 1 with an outline: here 31 - 1 - 1 = 29, which is the `foot` y above.

### Effects

`fx` is `burst`, `ring` or `slash`, with `frames`, `radius`, `ramp` (hot colour first) and optional `center`, `count`,
`seed` and `angle`. Keep hits short, 4 to 6 frames of 40 to 60 ms, with `"loop": "once"`.

## Autotiles and a map

```json
{
  "schema": "art2d.autotile.v1", "name": "meadow", "tileSize": 16, "seed": 5, "variants": 2, "edge": "#d8c890",
  "materials": [
    {"name": "water", "colors": ["#2f6fb0", "#3b7fc4", "#5fa8dc"], "walkable": false},
    {"name": "grass", "colors": ["#3f8f4a", "#4aa457", "#6cc070"]}],
  "map": {
    "vertices": ["1111111111111",
                 "1111111111111",
                 "1111000111111",
                 "1111000011111",
                 "1111100011111",
                 "1111111111111",
                 "1111111111111",
                 "1111111111111"],
    "actor": {"radius": 5, "ySquash": 0.6},
    "collision": {"rects": [[100, 96, 8, 8]]},
    "spawns": [{"id": "start", "x": 24, "y": 96}],
    "targets": [{"id": "chest", "x": 170, "y": 20}],
    "portals": [{"id": "east", "to": "cave", "trigger": {"shape": "rect", "x": 186, "y": 40, "w": 6, "h": 24}}]}
}
```

- Sixteen corner tiles per variant join the two materials. The build assembles a random map, compares it with the same
  map drawn in one piece, and fails on any differing pixel.
- `vertices` paints tile **corners**, one digit per corner: `0` is the first material, `1` the second. Thirteen by eight
  corners make a 12 x 7 tile map. `variants` breaks up repetition, `wobble` (0 to 1) roughens the border and `edge`
  colours it.
- `map` turns into `map.json`. Coordinates are world pixels, and `actor.ySquash` flattens the foot circle for a
  three-quarter view.
- Props go in `map.props` and are placed by `map.objects`. The image must be in the spec's folder or below. For a
  code-drawn prop, copy `frames/000-still.png` out of its `draw` folder:

```json
{"props": {"tree": {"path": "tree.png", "anchor": [12, 31],
                    "footprint": {"shape": "ellipse", "width": 12, "depth": 6, "offset": [0, -2]}}},
 "objects": [{"id": "tree-a", "prop": "tree", "x": 40, "y": 60},
             {"id": "tree-b", "prop": "tree", "x": 160, "y": 90, "flipX": true, "scale": 2}]}
```

  A prop without a `footprint` does not collide. Give trees and houses the footprint of their base, not of the picture.

## SVG

`draw --spec icon.svg --width 128` renders one self-contained SVG to `sprite.png`. External files, links and scripts are
refused. It suits smooth icons, not pixel art.
