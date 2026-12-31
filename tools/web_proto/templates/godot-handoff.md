# Godot handoff: __NAME__

Carry over decisions and evidence, **never code**. Do not port, translate or paste the prototype's JS/TS. Rebuild the
mechanic in Godot from this page. Leave a field as `NOT ASSESSED` rather than guess it.

## Brief

- **Question the prototype asked:**
- **Answer from play:** yes / no / unclear, and why
- **Core mechanic, in one sentence:**
- **Start, lose and restart:**
- **Left out on purpose:**
- **Prototype commit:**

## Keep pins

Values the user confirmed by playing. Copy each one from `src/config.ts` with its unit. Everything else is open to retune.

| Pin | Prototype value | Unit | Godot 2D value | Godot 3D value | Why it stays |
| --- | --- | --- | --- | --- | --- |
| _example: player.speed_ | 260 | px/s | 260 px/s | 8.125 m/s | _user: "feels quick but fair"_ |

### Units: pixels to meters

`pixelsPerMeter` in `src/config.ts` is the only scale. The last column uses the default of 32.

| Quantity | Prototype | Godot 2D | Godot 3D | At 32 px/m |
| --- | --- | --- | --- | --- |
| Distance, size | px | px (same number) | m = px / pixelsPerMeter | 32 px = 1 m |
| Speed | px/s | px/s (same number) | m/s = px/s / pixelsPerMeter | 260 px/s = 8.125 m/s |
| Acceleration | px/s² | px/s² (same number) | m/s² = px/s² / pixelsPerMeter | 960 px/s² = 30 m/s² |
| Time | s | s | s | no change |
| Steps | 1/60 s | physics tick at 60 Hz | physics tick at 60 Hz | 60 ticks = 1 s |
| Vertical axis | y down | y down | y up, so negate y | y 32 = -1 m |
| Angle | rad, clockwise on screen | rad, clockwise on screen | negate about +Z | no change |

## Seeded input log

Paste `verify.input.json`, or a log of the run worth reproducing. Ticks count from page load.

```json
{ "seed": 7, "ticks": 120, "events": [{ "tick": 0, "kind": "press", "action": "start" }] }
```

- **Expected at the last tick:** scene, score and player position from `window.game.state`
- Godot's random generator gives other numbers for the same seed. To match spawns, record their times and positions here.

## Reference captures

| File | Tick | What it must show |
| --- | --- | --- |
| `artifacts/verify.png` | live run | |

## Playtest notes

- **Who played, when, which commit:**
- **Keep** (their words):
- **Avoid** (their words):
- **Still open:**
