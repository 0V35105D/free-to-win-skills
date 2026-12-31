# __NAME__

- **Question this prototype answers:** _one sentence that play can prove wrong_
- **Core mechanic:** _one_

Replace the starter mechanic in `src/sim.ts`. Keep every tuning value in `src/config.ts`.

```sh
npm install
npx playwright install chromium --only-shell
npm run dev      # play it
npm run check    # types, simulation tests, build, browser check
```

- Controls: Enter or Space starts, arrow keys or A/D move.
- `?seed=<n>` picks the seed. `?manual=1` stops the live loop so `window.game.step(n)` drives it.
- `verify.input.json` is the seeded input log the browser check replays. Update it with the mechanic.
- The browser check writes `artifacts/verify-report.json` and `artifacts/verify.png`.
- Moving to Godot: fill in `godot-handoff.md`. Code stays here.
