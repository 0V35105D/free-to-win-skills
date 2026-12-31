# HUD and menus

## What earns a place

| Information | Needed for which decision | How often | Shown | Hidden when |
|---|---|---|---|---|

Nothing without a decision. Prefer to show it in the world (a limp, a glow, an empty quiver) before drawing a panel.

## Budgets *(starting points)*

| | Limit |
|---|---|
| Elements at once | 8 |
| Screen covered while exploring | 12 % |
| Screen covered while fighting | 22 % |
| Covered in the middle 40 % of the screen | 5 % |
| Panel opacity over play | 65 % |
| Text at 1080p | 18 px and up; menus 24, HUD numbers 20 |
| Icons | 40 px and up |
| Text contrast | 4.5 to 1 against the worst background it can meet |
| Distance from the edge | inside the 90 % safe area |

Measure on a capture of the busiest moment, not on an empty scene.

## States

| State | On screen | Priority when two things compete |
|---|---|---|
| exploring, fighting, talking, paused, dead, first time | | |

- One message at a time, the most urgent first. Queue the rest or drop it.
- Danger shows near the thing it is about. Totals sit in a corner.
- A value changes with a short count or flash. A value that hurts is felt before it is read.

## Menus

- Every screen works with keyboard, gamepad and mouse, and has a visible focus from the first frame.
- Cancel always goes back one step, and never loses typed or chosen things silently.
- The default button is the safe one. Deleting, overwriting and quitting ask once, with verbs on the buttons ("Delete save").
- From launch to playing in three inputs or fewer. Restart in one.
- Settings apply at once, and can be opened during play.
- Prompts show the device in use, and change when the player switches.

## First-time help

- Taught where it is needed, by doing, one thing at a time. The prompt goes away once the player has done it.
- Nothing disappears by itself in under five seconds, and everything can be read again.

## Check it

- Resolutions: 1280×720, 1920×1080, an ultrawide, and a phone if it is a target. Longest language, largest numbers, empty lists.
- Headless Godot opens a 64×64 window, so a layout test sets `root.size` first.
- Someone else finds a named setting without help.
