---
paths: ["prototypes/**"]
---

# Quick Web Prototype Rules (TS / Canvas / Three.js)

- Keep each prototype scoped to one falsifiable question, one core mechanic or loop, and start/lose/restart states with tuning values in config.
- Expose `window.game` (`scene`, `state`, `press`, `hold`, `step`) backed by a fixed `1/60s` timestep and seeded RNG.
- Fail browser verification on uncaught exceptions, `console.error`, failed HTTP requests, and blank/frozen frames; include a 5-second live-loop run (never `?manual=1` only).
- Porting to Godot carries over the brief, `Keep` pins with units, seeded input log, reference captures, and playtest notes — never raw JS/TS code.
- Preserve Three.js MIT notices in shipped prototype bundles.
