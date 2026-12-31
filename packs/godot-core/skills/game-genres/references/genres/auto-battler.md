# Genre: auto-battler

> Buy units, arrange a team on a board and watch it fight on its own

- **Family:** Strategy and tactics
- **Matches:** autobattler, auto chess
- **Camera:** `static`, the board and shop fit the window; `strategy` for a wider battlefield.
- **Enemy variety floor:** 3 kinds in the first slice (a hypothesis, not a measurement)
- **Online:** The first slice fights teams stored with the game. Live opponents, shared draft pools and teams
  uploaded by other players need a server.
- **Sources:** keys such as `[s01]` resolve in [sources.md](../sources.md)

Keep deep simulation for later: a first slice uses a small roster with simple automatic attacks and fixed
opponent teams.

## Defaults

- **draft-then-watch**: Recruit a team between rounds, then let its units fight without attack inputs. Why:
  the fight tests the team the player chose. Break it when: the player steers a fighter during combat, an
  action game with automatic allies. [s57]
- **shop-tradeoffs**: Buy units with a limited gold budget, so the opening shop asks what to leave behind.
  Why: buying everything removes the choice. Break it when: the roster is given and the whole puzzle is where
  to put it. [s58]
- **formation-matters**: Arrange the team on the board before deploying it. Why: where a unit starts is part
  of the plan. Break it when: combat has no positions, only a collection of effects resolving in order. [s38]
- **units-combine**: Give units abilities that work with other units in the roster. Why: the team offers
  combinations worth trying. Break it when: each unit is self-contained and the challenge is only its
  position. [s56]

## Feel

- **planning-breath**: Let the player finish shopping and arranging before starting combat, with no planning
  countdown. Why: the player can think through a change. Break it when: a shared round clock is part of the
  contest. [s56]
- **spells-read**: Give abilities visible effects that can be followed through the fight. Why: watching
  explains which part of the team worked. Break it when: combat is deliberately reduced to a text report.
  [s59]
- **inspect-a-unit**: Selecting a unit opens its ability and traits while planning. Why: the player can check
  the rules behind a combination. Break it when: the roster is so plain that each unit's full rules already
  fit beside it. [s60]

## Feel variants

- **planner**: Calm planner: untimed preparation, then watch the formation do its work. [s56], [s38]
- **combo**: Clever combinations: recruit units for how their abilities work together. [s56]

## Pitch choices

- **The team:** units bought between rounds (default) · a fixed roster to arrange · items on a board that
  fight through their effects.
- **Positions:** a board with a front and back (default) · an ordered line · a wide field of squads, with the
  simulation built later.
- **Stakes:** a short run against stored teams (default) · an isolated formation puzzle · a contest against
  live players, later.
- **What the player sees:** board and shop together, `static` (default) · an angled battlefield with pan and
  zoom, `strategy`.
- **Feeling:** the player feels clever by choosing a team whose abilities work together, then seeing that
  combination win the fight, because the fight shows each ability in the order it goes off ([s56]).

## Later systems

- **Small follow-up:** Faster combat playback
- **A system of its own:** Equipment crafting and branching unit upgrades · Interest, streak income and a
  shared shop pool
- **More of what is there:** A larger roster and more opponent teams
- **Unproven:** Large armies with autonomous pathfinding
- **Needs a server:** Live matches, ranking and uploaded opponent teams

## In a mashup

The auto-battler leads recruiting, placement and automatic fights. A roguelike leads the run and its rewards.
A creature collector leads who joins the roster and how they grow. A card half leads the offers in the shop.
An economy half leads income and prices; combat still tests what the player bought and where they put it.
