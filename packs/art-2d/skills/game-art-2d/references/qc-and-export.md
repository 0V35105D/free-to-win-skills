# Checks, registration and export

Up: [INDEX.md](INDEX.md).

## When a check fails

| Check | Meaning | Fix |
|---|---|---|
| `border-is-clear`, `no-key-left` (`matte`) | the subject touches the border, or backdrop remains | give the picture a margin and a flat backdrop; a deliberate key colour inside needs `--protect` or `--keep-enclosed` |
| `pixel-grid` (`snap`) | no regular cell grid | the art is smooth or was resized with blur: use `matte`, or pass `--cell` if you know the size |
| `cell-purity` (`snap`) | cells hold mixed colours | wrong `--cell`, or painted detail finer than one cell |
| `palette-lock-shift` (`snap`) | the locked palette lacks a needed colour | add the colour to the palette |
| `cell-spill`, `sheet-edge`, `empty-cells` (`qc`) | a pose crosses its cell, is cut off, or is missing | wrong `--grid`, or redraw with more room |
| `head-ratio` (`qc`) | the figure changes proportion in a frame | redraw that frame |
| `near-duplicates` (`qc`) | two frames are the same | drop one, or `--allow-duplicates` for a hold |
| `loop-join` (`qc`), `repeats`, `join-change-ratio` (`loop`) | the last frame does not lead into the first | use a longer clip, or `loop --whole once` for an action |
| `protected-unchanged`, `outside-edit-unchanged` (`locality`) | an edit reached pixels it should not | redo the edit; RGBA is compared, so opaque black is not the same as empty |
| `edit-is-visible` (`locality`) | the edit box did not change | the edit was lost |
| `accent-found`, `accent-is-an-accent` (`team-mask`) | the colour is absent, or covers nearly everything | pick the real accent |
| `inside-canvas` (`register`) | a pose touches the canvas edge | `--pad L,T,R,B` |
| `all-reachable` (`map nav`) | a spawn, target or portal is blocked for this actor | widen the gap, or move the point |
| `exits-reachable`, `surfaces-reachable` (`map layout`) | the jump is too short or too low | move the platform; do not raise the jump just for the check |

Known limit: `snap` refuses small cells, about 4 px, that are also blurred. Ask for a larger or sharper picture.

## Edits and team colours

```bash
python3 tools/art2d/cli.py locality --before art/hero.png --after art/hero-hat.png --edit-box 8,0,24,10 --out art/hat-check
python3 tools/art2d/cli.py team-mask --input art/hero.png --accent #3b5dc9 --out art/hero-team
```

Boxes are `x0,y0,x1,y1`, with x1 and y1 outside. `--exact` counts every changed byte: use it for pixel art.
`team-mask` writes `base.png`, where the accent is grey, and `mask.png`. In the shader multiply the base by the team
colour where the mask is white.

## Clips animated from a still

```bash
python3 tools/art2d/cli.py register prepare --master art/hero.png --name hero --canvas 512,512 --sampling nearest --out art/hero-job
python3 tools/art2d/cli.py matte --input in/clip-frames --sampling nearest --out art/clip-keyed
python3 tools/art2d/cli.py register apply --job art/hero-job/job.json --frames art/clip-keyed --out art/hero-clip
```

`prepare` writes `reference.png`, the still on a key backdrop. Animate that picture without cropping or resizing it.
`apply` maps every frame back with the one recorded transform, so size and height stay true. Never fit each frame to its
bounding box: the figure would pulse.

`--lock feet` pins the lowest pixel of each frame to the still's. It steadies a walk with a trembling camera. Never use it
on a jump: the check refuses a foot line that travels a tenth of the body height, but a smaller hop would be flattened.

## Godot 4.8

| File | Holds |
|---|---|
| `<name>.png`, `<name>.frames.tres` | atlas and `SpriteFrames` with durations and loop mode per clip |
| `<name>.tscn` | `AnimatedSprite2D` with the anchor as offset; the first clip starts by itself |
| `<name>.events.json` | frame events with `timeMs`; the game must read and fire them |
| `<id>.tileset.tres` | tiles with terrain, a `walkable` custom data layer, collision and navigation polygons |
| `<id>.tscn` | `Layer_*`, `WorldBounds`, `Props/<id>`, `Spawns`, `Targets`, `Portals`, and `Solids`, `Materials` or `WalkBounds` if used |

Import first, then open the scene:

```bash
godot --headless --path game --import
```

An `.import` file with `valid=false` means that Godot rejected the image, even though the command exits 0. Search for it.

- Pixel art gets nearest filtering on the root node, and children inherit it. `--filter linear` is for smooth art.
- The scene is generated. Instance it in your own scene and add scripts there, so that `--force` can replace it.
- A border tile reads `walkable = false` although part of it is open. Its collision is exact to a quarter tile, so use
  physics or navigation for movement and `walkable` only for coarse rules.
- The navigation mesh comes from tiles alone. It has no margin for the actor and no holes around props or solids. Give
  agents avoidance, or bake a `NavigationRegion2D` if paths must keep clear of props. `map nav` does count all of them.
- Only one `collision.walk` region can be exported.
- `Portals` are `Area2D` nodes with the destination in the `to` metadata.

## Web

`<name>.canvas.json` has pixel rectangles for `drawImage`. `<name>.three.json` has texture `offset` and `repeat` per frame,
with v pointing up. Both hold clips, durations and events. For pixel art set `ctx.imageSmoothingEnabled = false`, or
`NearestFilter` without mipmaps, and scale by whole numbers. Maps have no web export; `map.json` is plain data that a
prototype can read.

## Side-view levels

A layout lists ground, gap and hazard `spans` from left to right without holes, optional one-way `platforms`, spawns and
exits, and the controller's `jumpHeight`, `jumpDistance` and `stepUp` in pixels. Measure those three in the running game.
The model is a simple arc: it ignores ceilings, walls and moving platforms, so play the tight jumps yourself.
