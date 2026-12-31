---
name: game-art-2d
description: Draw, clean, check and export 2D game art offline for Godot 4.8 or web - pixel sprites, walk cycles, autotiles, maps, sprite sheets. Not for UI, 3D or paid generators.
---

# 2D art, animation and maps

Everything here is Class 0: local, free, no network. One command, `tools/art2d/cli.py`, does the work and judges it. Add
`--help` to any verb for its options. It needs Pillow and numpy. scipy only makes large mattes faster, and `resvg-py` is needed only for SVG. If they are
missing, ask before you install anything.

## Pick the route

| You have | Do |
|---|---|
| Nothing yet | **Draw it as code** (below). This is the default for sprites, tiles, icons and effects. |
| A picture on a flat magenta, green or blue backdrop | `matte`, or `snap` if it is enlarged pixel art |
| A sprite sheet or a folder of frames | `qc`, then `loop` |
| A clip animated from your own still | `register prepare` before, `register apply` after |
| An edited copy of finished art | `locality` |
| One sprite that needs team colours | `team-mask`, or a PixelSpec `variants` entry |
| A map or a level | `draw` an autotile spec, then `map nav` or `map layout` |

If code-drawn art cannot reach the look the user wants, say so and stop. Paid generation is a separate, user-run step.
Never start it from here.

## Draw as code

1. Write a PixelSpec: a palette, layers of character rows or shapes, two-bone limbs, clips.
   Copy the example in [pixelspec.md](references/pixelspec.md).
2. Draw it.
3. **Open `atlas.png` and look at it, enlarged.** The checks prove that pixels are clean, not that a drawing reads as a
   hero. Fix the silhouette first, then the colours, then the motion.

```bash
python3 tools/art2d/cli.py draw --spec art/src/hero.json --out art/hero
python3 tools/art2d/cli.py draw --spec art/src/hero.json --variant red --out art/hero-red
python3 tools/art2d/cli.py draw --spec art/src/meadow.json --out art/meadow
```

Keep the spec in the repo. It is the source, and the PNG is a build product: change the spec and draw again, never
paint over the PNG.

## Clean pictures you were given

```bash
python3 tools/art2d/cli.py matte --input in/knight.png --out art/knight
python3 tools/art2d/cli.py snap --input in/knight-pixel.png --out art/knight-1x
python3 tools/art2d/cli.py qc --sheet in/walk.png --grid 4,2 --cycle --out art/walk-qc
python3 tools/art2d/cli.py loop --frames art/walk-qc/frames --name walk --duration 80 --out art/walk
```

- Pixel art that is already at 1x: `matte --sampling nearest`. Enlarged pixel art: `snap`, which keys it as well.
- `snap` refuses art without a real pixel grid. That picture is not pixel art; do not lower `--min-grid` to force it.
- Compare colours and keep a cast consistent with `snap --palette other/palette.json`.

## Maps

```bash
python3 tools/art2d/cli.py map nav --bundle art/meadow/map.json --out art/meadow-nav
python3 tools/art2d/cli.py map layout --layout art/src/level1.json --out art/level1-check
```

`map nav` proves that an actor of the given size can walk from the spawns to every target and portal, on the same
collision the Godot export builds. Run it after every change to tiles, props or walls.

## Export

```bash
python3 tools/art2d/cli.py export godot --animation art/hero/animation.json --map art/meadow/map.json --out game/art/level1
python3 tools/art2d/cli.py export web --animation art/hero/animation.json --out web/public/hero
```

Then import and open it in the engine. What each file holds, and what to check there, is in
[qc-and-export.md](references/qc-and-export.md).

## Reading the result

Each command prints one JSON line.

| Exit | Meaning | Do |
|---|---|---|
| 0 | every check passed, `--out` was written | look at the picture |
| 1 | bad input or an existing `--out` | read `error` |
| 2 | wrong arguments | read the usage text |
| 4 | a check failed and **nothing was written** | read `failed`: each entry has `id`, `value` and `limit` |

- On exit 4 fix the art or the spec. Loosening a limit is the user's decision, so ask and say which one.
- `--out` must be new. `--force` replaces only a folder this tool wrote, and keeps files that others added to it,
  such as Godot's `.import` files.
- Never edit `animation.json`, `map.json` or `tileset.json` by hand: they pin their images by SHA-256.

## Before you hand over

- You looked at the picture itself, at game size and enlarged.
- Every command that made a delivered file ended with exit 0.
- The export was loaded in Godot or the browser, or you say plainly that it was not.
- Name the source spec, the output folder, and anything that still looks weak.

More detail: [references/INDEX.md](references/INDEX.md).
