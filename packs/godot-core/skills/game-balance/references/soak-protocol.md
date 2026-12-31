# Soak session

A long session shows what a short one can't: leaks, fatigue, stale content, late faults.

## Plan

| Field | Value |
|---|---|
| Length | at least the longest session the game is meant for |
| Focus | memory · stability · balance · fatigue |
| Build and commit | |
| Checkpoints | start, then every 15 to 30 minutes |
| Who plays | a person for fatigue and balance; a scripted run can cover memory and stability |

Before the start: a fresh launch, other programs closed, the measuring tool open and named. In Godot use the debugger's
Monitors tab, or print `Performance.get_monitor()` for `MEMORY_STATIC`, `OBJECT_NODE_COUNT`,
`OBJECT_ORPHAN_NODE_COUNT` and `TIME_FPS`. In a browser use the memory panel of the developer tools.

## Baseline and checkpoints

| Time | Memory | Nodes | Orphans | FPS | Crashes, hangs | Still fun? too easy, right, too hard | Seen |
|---|---|---|---|---|---|---|---|
| 0:00 | | | | | | | |

- Take the baseline after loading, in play, not on the title screen.
- Compare the same place in the game. A bigger level uses more memory, and that is not a leak.
- The "still fun" column holds the player's own words. Leave it empty for a scripted run.

## Judge

- **Leak:** memory or nodes rise at every checkpoint in the same place, and don't fall after leaving it. Give the rise per
  hour and the time until it hurts.
- **Fatigue:** the time of the first yawn, sigh, phone or "again?", in the player's words.
- **Content runs out:** the time when nothing new appeared for 15 minutes.

| Verdict | When |
|---|---|
| `FAIL` | a crash, a confirmed leak, or the player stopped wanting to go on. A crash at minute 20 counts, however short the run |
| `NOT ASSESSED` | the run ended before the planned length, nothing was measured, or it was only planned. Say which checkpoints are missing |
| `PASS_WITH_NOTES` | it ran the full length with small drift or tiredness |
| `PASS` | it ran the full length, every checkpoint is filled, nothing rose |

A short run can never pass: everything this looks for is invisible early.
