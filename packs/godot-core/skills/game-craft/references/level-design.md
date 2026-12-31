# Level design

## Sheet

| Field | |
|---|---|
| Purpose | the one thing this level teaches, tests or tells |
| Length | minutes for a first visit |
| Player arrives with | abilities, resources, knowledge |
| Player leaves with | |
| Feeling | one word at the start, one at the end |

**Map:** a rough plan is enough. `[S]` start, `[E]` exit, `[C]` fight, `[P]` puzzle, `[R]` reward, `[!]` story, `[?]` secret,
`[>]` one-way.

```
[S]--[C1]--+--[P]--[>]--[C2]--[!]--[E]
           |
          [?]--[R]
```

**Critical path:** numbered steps of what the player does. **Side paths:** how one notices them, what they ask, what they give.

| Encounter | Where | What makes it different from the last | Way out | Intensity |
|---|---|---|---|---|

## Rules

- **One idea per level.** Show it safely, use it, twist it, then ask for it under pressure.
- **Shape before looks.** Play it in grey boxes at real scale, with the real character speed, before any art.
- **Always a visible next step:** a landmark, light, movement or a line leads the eye. If a map marker is the only answer, the
  space has none.
- **Show the goal early,** then take the player away from it.
- **Gates are seen before their key.** A key found first is just an item.
- **Rewards sit where curiosity went.** A dead end with nothing teaches the player to stop looking.
- **Rest after a peak:** a place without threat, with something to look at.
- **Measure in the character:** jump length, jump height, dash and weapon range decide gaps, ledges and cover. Write them down
  once and build from multiples. When a value moves, every gap built on it is suspect.
- **No blind harm:** the player sees or hears a danger before it can hurt, at least the first time.
- **Backtracking brings something new,** or gets a shortcut.

## Pacing line

Draw intensity from 0 to 10 along the critical path. Look for two peaks of the same height in a row, a flat stretch longer than
a few minutes, and an ending that is lower than the middle.

## Check it

- Someone who has never seen it walks the critical path without help. Note where they stop, turn round or ask.
- Every side path was found by somebody, or it is only a cost.
- In Godot: no way to leave the level's bounds, no spot with no way out, navigation covers what enemies must cross.
