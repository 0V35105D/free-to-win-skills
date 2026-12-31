---
name: game-craft
description: "Game design craft: core loop, one-page brief, vertical slice, scope cuts, difficulty, levels, story, HUD, art direction, and a list of the agent's own calls."
---

# Game craft

The design belongs to the user. This skill makes it explicit, tests it cheaply, and reports every choice the agent made on
its own. It never settles an open question or adds a mechanic, a name or lore by itself.

## Which part

| The user wants | Do |
|---|---|
| an idea written down | the brief: [game-brief.md](references/game-brief.md) |
| to know if the idea works | **Core loop**, then **Vertical slice** |
| a check of a gameplay change against the design | **Own calls** |
| less work, or a date to hit | **Scope cuts** |
| a second look at the whole game | **Holism pass** |
| one area in depth | the matching file under **References** |

Genre defaults come from `game-genres`, numbers from `game-balance`, control and effects from `game-feel`, sound from
`game-audio`, and what players really do from `game-playtest`.

## Core loop

Write it as *does → gets → why again*, in the player's verbs. It holds when:

- the verb is fun with grey boxes, before any reward;
- the reward changes the next round (a new option, a new place, a new risk), not only a number;
- the player can lose something, or the brief says that nobody can;
- the hook, the thing that makes it this game and not its genre, is inside the loop and not beside it.

A loop that fails one of these is the first thing to fix. Features do not repair it.

## Vertical slice

1. **One falsifiable question:** "Does a new player get from start to resolution within N minutes, without help, and feel
   <what the brief promises>?" Write down what a *no* looks like before anything exists.
2. **Three to five minutes of play:** one full round of start, challenge and resolution, near final quality. Everything the
   loop needs is in. Everything else is out.
3. **Riskiest thing first:** the part most likely to sink the idea, not the easiest one.
4. **Day-3 stop check:** if the full round can't be played by day 3 of the plan, stop. The slice proves too much at
   once, or a basic assumption is wrong. Name which, and cut. Do not extend the date quietly.
5. **Cut content, never quality.** An ugly slice of a beautiful game answers nothing.
6. **Someone plays it cold.** Then one verdict:

| Verdict | When |
|---|---|
| `KILL` or `PIVOT` | the answer is no. The user picks which one |
| `NOT ASSESSED` | nobody has played the full round from the start yet |
| `PROCEED` | a player finished without help, acted meaningfully in the first 2 minutes, and said it felt right |

Keep a line per day of what got finished. It is the only honest number for planning the rest.

## Own calls

Every change contains choices the design never made: a speed, a colour, what happens in a case nobody named, a word on the
screen. List them before the work counts as done.

1. Read the changed files beside what they were made from: the brief, the design note, the task.
2. **Conflicts:** each place where the change breaks a settled rule, with both locations.
3. **Own calls:** each choice a player could notice, or later work would have to agree with, that none of the sources makes.
   One line each: what, where, and one real alternative.

   > Coins fall at 70 px/s (`config/coins.tres`); the brief names no speed. Alternative: 45, readable on a phone.

4. The user keeps or changes each one. No answer means not kept. Kept calls go into the brief, so nobody asks twice.

File layout and variable names are not calls. Say one of:

- `Own calls: N, listed` · `Own calls: none beyond the design (read: <files>)`
- `Own calls: NOT ASSESSED — <no changed files, or no design source to compare with>`

## Scope cuts

- Rank features by what the loop loses without them. Cut from the bottom, whole features, not halves of five.
- Each cut moves to *Out of scope* with a reason and a date. A cut nobody wrote down comes back.
- Count what was planned and what was added since. Over a quarter more is a decision for the user, not drift. When there is
  no written plan, the growth is `NOT ASSESSED`, never 0 %.
- First candidates: a second currency, a second enemy that acts like the first, crafting, procedural variety before one
  good level, online play, languages before the text is final.

## Holism pass

Look at the game as one thing, after the parts are fine. Answer each with a place in the game, not an opinion:

| Question | A bad sign |
|---|---|
| Do look, sound, words and controls promise the same game? | a cozy palette over a punishing timer |
| Does every system feed the loop or another system? | a menu that only feeds itself |
| Which two systems contradict each other? | stealth that is slower and pays less than fighting |
| What does the player do for no reason? | walking back, confirming, waiting |
| What is the same as in every game of its genre? | the hook is only in the title |
| Where does the first quarter hour lose someone? | the third text box |
| Who is shut out? | hold-only, colour-only, tiny text |

Give at most five findings, most harmful first, each with the smallest change that would fix it.

## References

[INDEX.md](references/INDEX.md). Read the one the question is about.

[game-brief.md](references/game-brief.md) · [difficulty-curve.md](references/difficulty-curve.md) ·
[level-design.md](references/level-design.md) · [narrative.md](references/narrative.md) ·
[art-bible.md](references/art-bible.md) · [hud-ux.md](references/hud-ux.md) ·
[player-journey.md](references/player-journey.md) · [accessibility.md](references/accessibility.md)

## Report

Verdict first: `FAIL`, `NOT ASSESSED`, `PASS_WITH_NOTES` or `PASS`, the first that applies. Then conflicts, own calls, and
what was not looked at. Whether it is *fun* or *beautiful* is the user's to say.
