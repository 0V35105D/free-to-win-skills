# `window.game` contract

The browser check knows a prototype only through this object, the first `<canvas>` and `verify.input.json`.

| Member | Contract |
| --- | --- |
| `scene` | Current scene name. Active play must be `"play"`; other names are free (`"title"`, `"lose"`, `"win"`) |
| `state` | A copy of the state, plain JSON data. Must have `tick` |
| `state.tick` | Fixed steps since page load, in every scene. Never resets, also not on restart |
| `press(action)` | One press, used up by the next step |
| `hold(action, down = true)` | Holds an action until `hold(action, false)` |
| `step(count = 1)` | Advances exactly `count` steps of 1/60 s, then draws |

## Rules behind it

- **Fixed step.** The display's frame rate decides how many steps run, never how long one is.
- **Seeded.** All randomness goes through `mulberry32`, whose state lives in `state.rng`. No `Math.random` or `Date` in
  the simulation. Restart uses the same seed again; `?seed=<n>` picks another.
- **`?manual=1`** stops the live loop, so only `step()` moves time. Use it for replays, never as the only check.
- **Restart from anywhere.** The first action in the input log must start play from every scene other than `"play"`. The
  live check presses it again after a loss.
- **Something moves on the canvas during play.** An idle animation is enough. The check hides the HUD, so text over the
  canvas does not count.

## Input log: `verify.input.json`

```json
{
  "seed": 7,
  "ticks": 120,
  "events": [
    { "tick": 0, "kind": "press", "action": "start" },
    { "tick": 10, "kind": "down", "action": "right" },
    { "tick": 40, "kind": "up", "action": "right" }
  ]
}
```

`kind` is `press`, `down` or `up`. An event applies just before the step with its number, counted from page load. The
first event starts play and at least one gameplay input must follow.

## Report: `artifacts/verify-report.json`

| Field | Fails when |
| --- | --- |
| `errors` | Any entry: `pageerror`, `console.error`, `crash`, or `harness` (the check could not finish) |
| `failedRequests` | Any entry: HTTP status of 400 and up, or a request that never completed |
| `scriptedFailures` | Any entry: wrong step count, play never reached, replay differs, or input without effect |
| `liveSeconds` | Under 5 |
| `liveTicks` | Not above 0 |
| `blankFrame` | `true`: the canvas is one flat colour. `null`: nothing to judge |
| `frozenFrame` | `true`: two captures in a row during play are byte-identical. `null`: no two captures to compare after the 5 s mark, so the machine or the round was too slow or too short |
| `screenshot` | Missing |

A 404 usually shows up twice, because Chromium also logs it as a console error.
