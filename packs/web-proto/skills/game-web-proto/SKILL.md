---
name: game-web-proto
description: Quick web prototype in TypeScript on browser canvas or Three.js. Scaffolds a Vite proto, checks it live in headless Chromium, prepares a port to Godot. Not for live sites.
---

# Quick web prototype

Answer one gameplay question in the browser, then keep the answer and throw the code away. Everything here is Class 0:
local and free.

## 1. Frame it

Write these in the prototype's `README.md` first:

- **One question** that play can prove wrong. "Is it fun?" is not one; "Can a new player dodge for 20 s by reading the
  shadows?" is.
- **One core mechanic**, with start, lose and restart.
- What is left out: menus, saves, art and sound, unless the question is about them.

## 2. Scaffold

```sh
python3 tools/web_proto/scaffold.py --template canvas --out prototypes/<slug> --name <slug>
```

| Template | Use it when |
| --- | --- |
| `canvas` | The question is about 2D movement, timing, rules or layout. Default. |
| `three` | Depth, camera or 3D space is part of the question. |

These are the only two templates. A non-empty folder is refused; `--force` overwrites the scaffold's files, including
edited ones, and leaves the rest. Then, inside the prototype:

```sh
npm install
npx playwright install chromium --only-shell
npm run check
```

Commit `package-lock.json` with the prototype. Each prototype is standalone and carries its own copy of the checker.

## 3. Build the mechanic

| File | Holds |
| --- | --- |
| `src/config.ts` | Every tuning value, with its unit |
| `src/sim.ts` | The rules. No DOM, no clock, no `Math.random` |
| `src/sim.test.ts` | Vitest checks of the rules |
| `src/render.ts` | Drawing only. Reads the state, never changes it |
| `src/main.ts` | Keyboard, fixed 1/60 s loop, `window.game` |
| `verify.input.json` | Seeded input log that the browser check replays |

Replace the starter dodge mechanic, and update `verify.input.json` in the same change. Keep the `window.game` contract:
[references/window-game-contract.md](references/window-game-contract.md).

## 4. Check it

`npm run check` does types, rules, build and browser. The browser part replays the input log, then plays the live loop
for at least 5 real seconds without `?manual=1`.

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | `PASS` | No rule failed |
| 1 | `FAIL` | See `reasons` in `artifacts/verify-report.json` |
| 2 | `NOT ASSESSED` | No build, no Playwright or no Chromium. Never report this as a pass |

It fails on an uncaught error, `console.error`, a failed request or HTTP status of 400 and up, a canvas of one flat
colour, a canvas that stops changing during play, a live loop that does not advance, or input that has no effect.

- Fix the prototype, not the rule. If a rule looks wrong, show that first with the raw report.
- Open `artifacts/verify.png` and say what is in it. A pass does not mean it looks right.
- The check drives `window.game`, not real keys. Try the keyboard once by hand.
- Only the user can say how it feels.

## 5. Finish

- Record the answer: yes, no or unclear, in the user's words where they played it.
- Going to Godot: fill in `godot-handoff.md`, following [references/godot-handoff.md](references/godot-handoff.md).
  Values, inputs, captures and notes cross over; JS/TS never does.
- Sharing a `three` build: keep `THIRD-PARTY-NOTICES.txt` in it. The build copies the Three.js MIT notice there.

All references: [references/INDEX.md](references/INDEX.md).
