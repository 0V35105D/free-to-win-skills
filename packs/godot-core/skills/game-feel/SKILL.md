---
name: game-feel
description: "Game feel in order: control response, simulation, forgiveness (input buffer, coyote time, hit-stop), then capped juice. Only the user can say it feels right."
---

# Game feel

Feel is built from the bottom up. Effects on top of a sluggish control make a loud sluggish game. Work through the layers in
order, and don't start one while the one below still fails.

| Layer | Question | Starting values |
|---|---|---|
| 1. Control | Does it do what I pressed, when I pressed it? | something visible within 50 ms of the press, full speed in 0.05 to 0.2 s |
| 2. Simulation | Does it move like one believable thing? | own gravity up and down, turn faster than start, fixed step |
| 3. Forgiveness | Does it understand what I meant? | input buffer 100 to 200 ms, coyote time 4 to 6 frames, hit-stop 3 to 10 frames |
| 4. Juice | Did it work, and how much? | sound and picture together within 50 ms, everything scaled and capped |

Frames mean frames at 60 per second; store them as seconds. [feel-layers.md](references/feel-layers.md) has every value, what it
changes and what goes wrong. All of them are places to start tuning, not targets.

## Work

1. **Get the complaint in the user's words,** and the moment it happens. "Floaty" while jumping and "floaty" while aiming are two
   different layers.
2. **Find the lowest layer that fails.** The table of complaints in the reference maps words to layers.
3. **Strip the juice.** Switch shake, particles, hit-stop and flash off. If it still feels right, the lower layers hold. If not,
   that is where the work is.
4. **Change one value,** by enough to notice (a quarter, not a twentieth). Put it in a config or an export, with its unit.
5. **Let the user play both,** old and new, without saying which one is which when that is possible.
6. **Keep what they loved** as a pin in the brief's *Keep* list, so `game-playtest` notices when it moves.

## Juice has a cap

- Strength follows the event. A pistol and a rocket must not shake alike, so pass in the damage or the speed.
- Overlapping effects add up to a limit and no further: one shake value from 0 to 1, a cap on hit-stop per second, one flash at
  a time. Ten hits in a frame are not ten hit-stops.
- Rare events get more than frequent ones. When every hit is a celebration, the last hit has nothing left.
- Too much is as bad as none. If an effect hides the danger or the player, it goes first.
- Shake, flash, rumble and slow motion each have a setting, down to zero. At most three flashes per second.
- Effects move pictures, never the collision: shake the camera, squash the sprite, leave the body alone.

## What counts as evidence

| Claim | Who can make it | Evidence |
|---|---|---|
| the value is what the design says | the agent | the file and line, or a test on a fixed step |
| the buffer accepts a press 120 ms early, and not 250 ms early | the agent | a scripted input run |
| a full-strength hit never shakes more than the cap | the agent | a test that fires many hits at once |
| picture and sound start in the same frame | the agent | a frame-by-frame capture |
| **it feels good, tight, heavy, right** | **only the user, with the controls in hand** | their words, dated |

Until the user has played it, write `Feel: NOT ASSESSED — not played by the user`. Never write that something "feels great now",
and don't take a passing test, a video or your own reading of the code as a yes. Headless runs say nothing about feel.

## In the engine

Godot recipes with code (shake, hit-stop, flash, squash, knockback, platformer control) are in the `game-godot` skill under
`game-feel`, `2d` and `3d`. On the web, step the simulation at a fixed 1/60 s and draw in between; read input when it arrives, not
once per drawn frame.

## Report

```
Complaint: "<their words>" at <moment>
Layer: control | simulation | forgiveness | juice, because <what showed it>
Changed: <value, file, from, to, unit>
Checked by the agent: <test or capture, result>
Feel: "<their words>", <date> | NOT ASSESSED — not played by the user
```

[INDEX.md](references/INDEX.md) lists the references.
