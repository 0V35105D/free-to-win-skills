# Game brief

One page. If it needs two, the idea is two games. Everything the agent filled in alone ends with *(guessed)*, everything
taken from a sheet or a reference with *(from …)*. The user's own words stay their own words.

```markdown
# <Title>

**Pitch:** <one sentence: who you are, what you do, what makes it different>
**Genre:** <…>   **Controls:** <verb: input, …>
**Hook:** <the thing that makes it this game and not its genre>
**Question:** <what the first build must answer, with a possible no>
**Kill condition:** <when to drop the idea, not how a player loses>
**For whom, what they feel:** <one line>

## Look
- View: <2D, 2.5D, 3D> · Camera: <angle, zoom, what it follows>
- Shapes, palette with roles, one signature detail: <…>
- References: <game or picture: the one thing taken from it>

## First minute
<What the player sees and does, step by step, up to the first moment the hook pays off. Taught by doing.>

## Core loop
- <does → gets → why again>

## Challenge
<The first real trouble: when it comes, what it is, what losing costs, what changes later.>

## Goal and failure
<How a session ends well, and how it ends badly. A cozy game still says when a session feels complete.>

## Features
- [ ] <only what the game is not itself without; more than seven is not a first version>

## Systems
- <system> · in the slice | thin stand-in | later

## Keep
- <what the user loves in the build, in their words> · pins: <name value, name value>

## Avoid
- <what they don't want, in their words>

## Out of scope
- <not now, with the reason and the date>

## Build order
1. <the riskiest part of the loop, with the goal and the way to lose>
```

## Rules

- **Required before anything is built:** pitch, core loop, goal and failure, features, out of scope, build order. The
  rest may be guessed and marked.
- **Keep** stays empty until the user has played. `game-playtest` fills it, and its pin check reads the `pins:` part.
- **Avoid** beats every default, reference and guess.
- A change to the brief is the user's decision. Note the date and what it replaced.
- When code and brief disagree, that is a finding. Don't quietly edit the brief to match.
