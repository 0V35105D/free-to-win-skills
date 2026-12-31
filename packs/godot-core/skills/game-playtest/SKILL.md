---
name: game-playtest
description: "Playtest sessions: plan one, take notes in the player's own words, sort them into Keep, Avoid and out of scope, and check that pinned values they loved did not move."
---

# Playtest

A playtest finds out what a person did and felt. The agent prepares, listens, sorts and checks numbers. It never says that
the game is fun, never guesses how it felt, and never fills in an answer nobody gave.

## Before

1. **One question** the session must answer, with what a *no* would look like. "Is it fun?" is not one. "Do they dash through
   the crowd on purpose by minute three?" is.
2. **The exact build:** commit, platform, input device. It starts and can be finished, tried by you.
3. **Pins hold:** run the pin check below, so an earlier favourite didn't get lost.
4. **The script for the user:** what to say (little), what not to explain, how long, what to write down.
   [session-template.md](references/session-template.md) has the whole sheet.

## During

- Someone who hasn't seen the game is worth more than ten who have. Alone? Leave it for two or three days, then play from the
  start in one sitting, fixing nothing.
- Say nothing. A question from the player is a finding: note it, and answer "what would you try?".
- For feel, watch in silence. For menus and first steps, ask them to think aloud.
- Write down what happened, with the time, before what it means.

## After

Ask one question at a time, and wait:

1. Tell me what you were doing in this game.
2. When did you want to go on? When did you want to stop?
3. What did you try that didn't work?
4. What should never change?
5. What do you never want to see again?

A vague answer gets one follow-up: "Which moment was that?" Then sort. Every line keeps the player's words, and the agent's reading
stands apart from them:

| Heap | Contains | Goes to |
|---|---|---|
| **Keep** | what they loved, with the values behind it as pins | *Keep* in the brief |
| **Avoid** | what they rejected | *Avoid* in the brief; it beats every default from now on |
| **Broken** | crashes, stuck places, wrong numbers | the project's normal repair work, not design |
| **Numbers** | too long, too weak, too much | `game-balance`, with a target |
| **Unclear** | didn't see it, didn't understand it | `game-craft`, HUD or first minutes |
| **Out of scope** | wishes for another game or later | *Out of scope*, with the date |

One person's wish is a wish. The same stumble by two people is a problem. What they did counts more than what they said.

## Pins

A *Keep* line can carry the values that make it feel that way:

```markdown
## Keep
- the dash feels snappy *(user)* · pins: dash_speed 14, dash_time 0.12 s
- the slime's lazy hop · pins: enemies/slime.tres:speed 40
```

```
python3 ${CLAUDE_SKILL_DIR}/scripts/check_pins.py <brief.md> [files or folders]
```

- `FAIL`: a pinned value moved. Show the old value, the new one and the place, and ask the user which one stays. Never
  change the pin to match the code by yourself.
- `NOT ASSESSED`: a pin was not found (renamed, removed) or is computed. Find the value by hand and fix the pin's name.
- `PASS`: every pinned value is where it was. That is all it says; other changes can still spoil the feel.

Run it before each session, and after each change that touches movement, combat, camera or tuning files.

## Report

```
Question: <…>       Answer: yes | no | NOT ASSESSED — <nobody played | they stopped at …>
Build: <commit, device> · Players: <how many, new or not>
In their words: <short quotes with times>
What happened: <deaths, retries, minutes per part>
My reading: <marked as mine>
Keep / Avoid / Broken / Numbers / Unclear / Out of scope: <…>
Next: <at most three, most harmful first>
```

Notes contain no real names or contact details. "Player 2, new to the genre" is enough.
[INDEX.md](references/INDEX.md) lists the references.
