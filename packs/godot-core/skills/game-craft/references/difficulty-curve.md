# Difficulty curve

## 1. Decide the promise

One sentence: *hard but fair*, *relaxed with peaks*, *as hard as you choose*. Everything below answers to it.

## 2. Which kind of hard

| Axis | Asks for | Typical levers |
|---|---|---|
| Execution | hands | attack interval, speed, window size |
| Knowledge | having learned | new enemy, hidden rule, no hint |
| Resources | planning | ammo, healing, cost |
| Time | speed | timer, waves |
| Decision | judgement | more options, less certainty |

Name the one or two axes this game is about. Raising a different axis reads as unfair, even when it is mild.

## 3. The curve

| Stretch | New thing | Main axis | Intensity 1 to 10 | Rest after it |
|---|---|---|---|---|

- **Sawtooth, not a ramp:** each step up is followed by a drop below the last peak, where the new skill feels easy.
- **Teach, try, combine, test:** a new thing first appears where failing costs nothing.
- **One new mechanic per five minutes at most** *(starting point)*. A new enemy, a new input and a new rule at the same time
  is three.
- **First failure:** decide when it comes, what it teaches and what it costs. A first death by something unseen teaches quitting.
- **First competence:** the moment the player does on purpose what went wrong before. Name the place. If you can't, the
  game doesn't have one yet.

## 4. Levers

| Lever | Usual range *(starting point)* | Reads as |
|---|---|---|
| Enemy health | 0.7 to 1.5 times normal | longer, not harder |
| Attack interval | 3.0 down to 1.2 s | pressure |
| Warning before an attack | 1.0 down to 0.4 s | reaction |
| Enemies at once | 1 to 5 that act together | reading the crowd |
| Lost on failure | 30 s to 8 min of play | stakes, then boredom |

Change behaviour before numbers: an enemy that uses cover is a new problem, an enemy with double health is the same one twice.

## 5. Settings

- Difficulty choices name what they change ("enemies attack less often"), and can change during play.
- Assistance is separate from difficulty, never mocked, and never locks content without saying so first.
- Hidden help (rubber-banding, pity) is written down in the brief, so nobody later "fixes" it.

## 6. Check it

`balance.py encounters` finds untaught spikes and long lulls in the intensity column. Only a playtest finds out whether 6
really is harder than 5: compare deaths and retries per stretch with the table.
