---
name: game-balance
description: "Balance math for games: TTK, DPS, pity timers, dominant options, economy sinks and sources, encounter pacing, matchup win rates, soak sessions."
---

# Balance

Numbers first, opinion second. Compute what can be computed, compare it with a target the design states, and leave the
rest open.

## Order of work

1. **Collect the numbers from the files that ship:** config, resources, scripts. Name each file. Never retype them from a
   design note, because the note is what you are comparing against.
2. **Collect the targets** from the brief or the design note. A value without a target is neither fine nor wrong: list it
   as `NOT ASSESSED — no target`, and offer a range the user can accept or change.
3. **Run the calculator** for each question below. Don't do this arithmetic in your head.
4. **Look for the degenerate strategy** no formula finds: standing still, kiting forever, selling back, skipping, stacking
   one stat, healing faster than anything hurts. Describe it as steps a player would take.
5. **Report,** then change numbers only after the user picks. One value at a time, and run the same command again.

## Calculator

`python3 tools/design_math/balance.py <command>` (`--help` shows the input of each). It works offline and prints JSON.

| Question | Command | What it settles |
|---|---|---|
| How long does this enemy live? | `ttk --hp 100 --damage 12 --rate 5 --mag 6 --reload 1.5 --target-min 1.5 --target-max 2.5` | hits needed, reloads paid, seconds. The first hit is at time 0 |
| Which weapon is stronger over time? | `dps --damage 12 --rate 5 --mag 6 --reload 1.5 --crit-chance 0.2 --crit-mult 2` | sustained damage; the reload is paid once per magazine |
| How unlucky can a player get? | `pity --chance 0.02 --pity 50 --target-max 40` | expected pulls and the share of players who hit the guarantee |
| Is one option always right? | `dominance file.json` | best in 80 % of states, picked 75 % of the time, or outside your percentage band |
| Does the economy hold? | `economy file.json` | missing sink, missing source, conversion loops that print money |
| Is the pacing readable? | `encounters file.json` | spikes over 2.5 times the average that nothing taught, lulls under 0.7 |
| Is the matchup fair? | `matchups file.json` | outside 45 to 55 % look into it, outside 40 to 60 % change it |

**Reading it:** the overall verdict is the first that applies: `FAIL`, `NOT ASSESSED`, `PASS_WITH_NOTES`, `PASS`. Leaving
out a target gives `NOT ASSESSED`, on purpose. Don't invent a target to turn it green.

## What the numbers cannot tell you

- **TTK is on paper.** Players miss, reload early and hide. Compare paper TTKs with each other, and measure the real one.
- **Statistics need data.** A win rate from 20 matches is noise; wait for hundreds. Don't flag outliers by standard
  deviations in a list of five or fewer: with five values nothing can ever be more than 1.79 away, so such a test always passes.
- **A dominant option can be the point,** such as a tool that is right for one job. Ask what else the player gives up.
- **The band, the spike and the lull limits are starting points** from practice, not laws. Say so when one decides something.

## References

[INDEX.md](references/INDEX.md): [economy-model.md](references/economy-model.md) for currencies, faucets, drains and loot
tables; [soak-protocol.md](references/soak-protocol.md) for long sessions.

## Report

```
Balance: <system>        Verdict: FAIL | NOT ASSESSED | PASS_WITH_NOTES | PASS
Read: <files with values> · Targets from: <file, or none>
| Value | Now | Target | Verdict |
Degenerate strategies: <steps, or "none found in <what you tried>">
Suggested changes: <value, from, to, what it should do> (ranked, none applied)
Not assessed: <what, and what would settle it>
```
