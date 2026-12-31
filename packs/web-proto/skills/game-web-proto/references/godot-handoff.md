# Handoff to Godot

The prototype answered a question. Godot gets the answer and the evidence, **never the code**: do not port, translate or
paste JS/TS. A browser loop written in GDScript misses what Godot does better, such as physics bodies, signals and scenes.

Fill in the `godot-handoff.md` that the scaffold put in the prototype.

| Part | What goes in | Common mistake |
| --- | --- | --- |
| Brief | Question, answer, mechanic in one sentence, what was left out | Listing features instead of the answer |
| `Keep` pins | Values the user confirmed by playing, with units | Pinning every value in the config |
| Seeded input log | `verify.input.json` or a run worth repeating, plus the expected end state | Expecting Godot's random numbers to match |
| Reference captures | Screenshots with their tick and what to look for | A picture with no note |
| Playtest notes | The user's words, kept apart from your reading of them | Filling in an answer nobody gave |

## Units

`pixelsPerMeter` in `src/config.ts` is the only scale, 32 by default.

| Prototype | Godot 2D | Godot 3D |
| --- | --- | --- |
| px, px/s, px/s² | Same number | Divide by `pixelsPerMeter` for m, m/s, m/s² |
| s | Same number | Same number |
| Steps of 1/60 s | Physics ticks at 60 Hz | Physics ticks at 60 Hz |
| y down | y down | y up, so negate y |

Write both numbers in the pin, for example `player.speed 260 px/s = 8.125 m/s`. A bare number is not a pin.

## Before handing over

- Every pin names its unit and why it stays.
- The input log still replays: `npm run verify` passes on the commit named in the brief.
- Anything not checked says `NOT ASSESSED`.
