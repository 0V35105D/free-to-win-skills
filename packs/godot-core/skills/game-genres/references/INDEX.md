# Genre sheets

One sheet per genre, plus one variant. `python3 ${CLAUDE_SKILL_DIR}/scripts/find.py --query "<verb, camera, structure>"`
picks the closest ones; this file is the full map.

**Combining genres:** [mashups.md](mashups.md) says which parent leads which system. **Links behind the `[s01]` keys:**
[sources.md](sources.md).

## How a sheet is built

- **Defaults** and **Feel** are rules: `- **id**: what to do. Why: … Break it when: …`. Follow a rule until its
  "Break it when" is true for this game, then say that you broke it and why.
- **Pitch choices** marked `(default)` are what to assume when the user hasn't said.
- **Later systems** are out of the first slice, grouped by cost: a small follow-up, a system of its own, more of what is
  there, unproven (nobody here has a known good recipe), needs a server, outside this suite.
- Everything without a source key is a design judgement. Nothing here is measured on players.

## Camera words

| Word | Meaning | Godot 4.8 | Web canvas or Three.js |
|---|---|---|---|
| `static` | the whole play space fits the window | no camera, or `Camera2D` that never moves | fixed transform |
| `topdown` | from above, follows the hero | `Camera2D` on the hero, or a tilted orthogonal `Camera3D` | translate by the hero's position |
| `follow2d` | side view that scrolls | `Camera2D` with limits and a dead zone | the same, clamped to the level |
| `orbit` | third person, the player turns the view | `SpringArm3D` + `Camera3D` | camera on a sphere around the hero |
| `first` | through the character's eyes | `Camera3D` on the head | pointer lock, yaw and pitch |
| `fixed` | a set 3D angle that follows or cuts | `Camera3D` with a constant offset | constant offset |
| `strategy` | a map with pan and zoom | `Camera2D` or tilted `Camera3D` moved by input | pan and zoom transform |
| `chase` | behind a vehicle, with lag | `Camera3D` smoothed towards a point behind | the same smoothing |

## Platforming and traversal

| Sheet | What it is |
|---|---|
| [platformer](genres/platformer.md) | Run and jump past hazards; the jump is the core verb |
| [puzzle-platformer](genres/puzzle-platformer.md) | Platforming where each level is a puzzle to solve |
| [metroidvania](genres/metroidvania.md) | A connected 2D map opened up by new abilities |
| [endless-runner](genres/endless-runner.md) | The character runs forever; the player jumps, slides or turns |
| [parkour](genres/parkour.md) | Move fluidly through 3D spaces with vaults, wall runs, climbs and slides |

## Shooters

| Sheet | What it is |
|---|---|
| [shoot-em-up](genres/shoot-em-up.md) | One craft dodges and fires across a scrolling screen |
| [twin-stick-shooter](genres/twin-stick-shooter.md) | Top-down; one stick moves, the other aims |
| [first-person-shooter](genres/first-person-shooter.md) | Shooting through the character's eyes in 3D |
| [survivors-like](genres/survivors-like.md) | Auto-attack hordes; the player moves and picks a build |
| [extraction](genres/extraction.md) | Go in, grab loot and get out alive; die and lose what you carried |
| [battle-royale](genres/battle-royale.md) | Many players drop onto a shrinking map; the last one standing wins |

## Melee, stealth and dread

| Sheet | What it is |
|---|---|
| [fighting](genres/fighting.md) | Head to head with a move set, life bars and rounds |
| [beat-em-up](genres/beat-em-up.md) | Brawl with many enemies along a scrolling stage |
| [character-action](genres/character-action.md) | Stylish melee in 3D, with combos, dodges and a rank for style |
| [soulslike](genres/soulslike.md) | Hard, deliberate fights; death drops what you carry near a rest point you return to |
| [action-adventure](genres/action-adventure.md) | Explore a world, fight by hand and solve its puzzles to open new places |
| [stealth](genres/stealth.md) | Get past or take out guards unseen by reading their routines |
| [survival-horror](genres/survival-horror.md) | A weak player, scarce resources; fleeing matters as much as fighting |

## Role-playing and runs

| Sheet | What it is |
|---|---|
| [action-roguelite](genres/action-roguelite.md) | Real-time runs that end in death; progress carries over |
| [traditional-roguelike](genres/traditional-roguelike.md) | Turn-based dungeon crawl, generated levels, permanent death |
| [action-rpg](genres/action-rpg.md) | Real-time fighting by hand; levels, gear and builds set the numbers |
| [turn-based-jrpg](genres/turn-based-jrpg.md) | Party battles fought in turns chosen from a menu |
| [creature-collector](genres/creature-collector.md) | Catch creatures, train a team and battle with it |
| [dungeon-crawler](genres/dungeon-crawler.md) | A party explores a grid dungeon in first person, step by step |

## Strategy and tactics

| Sheet | What it is |
|---|---|
| [turn-based-strategy](genres/turn-based-strategy.md) | Armies and cities moved a turn at a time on a map |
| [tactical-rpg](genres/tactical-rpg.md) | Grid battles fought by a party that grows between fights |
| [tactical-rpg-free-move](tactical-rpg-free-move.md) | The same battles without tiles: units move by distance and angle |
| [real-time-strategy](genres/real-time-strategy.md) | Gather, build a base and command an army in real time |
| [tower-defense](genres/tower-defense.md) | Place towers to stop waves before they reach the goal |
| [auto-battler](genres/auto-battler.md) | Buy units, arrange a team on a board and watch it fight on its own |
| [moba](genres/moba.md) | Two teams of heroes push lanes to destroy the other base |

## Cards and boards

| Sheet | What it is |
|---|---|
| [board-and-abstract](genres/board-and-abstract.md) | Chess, go and other board games, with an AI opponent |
| [card-battler](genres/card-battler.md) | Duel an opponent with a deck of cards built before the match |
| [roguelike-deckbuilder](genres/roguelike-deckbuilder.md) | Build a deck from rewards on a generated map; death ends the run |

## Building and management

| Sheet | What it is |
|---|---|
| [city-builder](genres/city-builder.md) | Grow a city from empty land, balancing housing, jobs and services |
| [colony-sim](genres/colony-sim.md) | Colonists' needs and moods drive a small settlement's stories |
| [management-tycoon](genres/management-tycoon.md) | Run a business or a place (tycoon), balancing money, staff and customers |
| [factory-automation](genres/factory-automation.md) | Build machines and belts that make things on their own, then scale them up |
| [idle-incremental](genres/idle-incremental.md) | Numbers grow exponentially, then reset for permanent bonuses |

## Survival, gathering and cozy life

| Sheet | What it is |
|---|---|
| [survival-crafting](genres/survival-crafting.md) | Gather and craft against hunger and threats, and build a base |
| [farming-life-sim](genres/farming-life-sim.md) | Farm through the seasons and build a life in a small town |
| [fishing](genres/fishing.md) | Cast, wait, hook and reel in fish, and fill a log of catches |
| [mining](genres/mining.md) | Dig down, collect ore, sell it and upgrade to dig deeper |
| [pet-raising](genres/pet-raising.md) | Raise and care for a creature that grows from how you treat it |
| [cozy-cleanup](genres/cozy-cleanup.md) | Clean, tidy, sort or decorate a space until it looks right |

## Puzzles and words

| Sheet | What it is |
|---|---|
| [falling-block-puzzle](genres/falling-block-puzzle.md) | Falling pieces placed so rows or groups clear before the stack tops out |
| [grid-puzzle](genres/grid-puzzle.md) | Push blocks onto targets; a wrong push can make it unsolvable |
| [logic-puzzle](genres/logic-puzzle.md) | Pure deduction on a grid of clues, from picture logic to mines |
| [physics-puzzle](genres/physics-puzzle.md) | Aim, launch or place things and let physics solve the level |
| [word-game](genres/word-game.md) | Make or find words from letters under a set of word rules |
| [trivia-quiz](genres/trivia-quiz.md) | Answer factual questions against a clock or other players |
| [hidden-object](genres/hidden-object.md) | Find listed items or characters in a cluttered scene |

## Story and investigation

| Sheet | What it is |
|---|---|
| [visual-novel](genres/visual-novel.md) | A story in text boxes over art, with choices and several endings |
| [point-and-click](genres/point-and-click.md) | Explore drawn scenes, click items, solve puzzles to move the story on |
| [walking-sim](genres/walking-sim.md) | Walk through a place and find its story, with little or no challenge |
| [detective](genres/detective.md) | Gather clues and reason out what happened |

## Vehicles, sport, rhythm and arcade

| Sheet | What it is |
|---|---|
| [racing](genres/racing.md) | Drive a vehicle to finish first, or to wreck the others |
| [arcade-sports](genres/arcade-sports.md) | A sport stripped down to fast, exaggerated play |
| [flight](genres/flight.md) | Fly a plane, glider or ship through the air or space |
| [sailing](genres/sailing.md) | Sail a ship with the wind, explore the sea and fight other ships |
| [skate-and-surf](genres/skate-and-surf.md) | Ride a board or a wave, chain tricks and keep a line going for score |
| [rhythm](genres/rhythm.md) | Press inputs in time with a song |
| [arcade-classic](genres/arcade-classic.md) | A single-screen arcade game played for a high score |

## Shared play and making things

| Sheet | What it is |
|---|---|
| [party-game](genres/party-game.md) | Short rounds several people play on one screen, for laughs |
| [co-op](genres/co-op.md) | Two or more players work together against the game |
| [competitive-multiplayer](genres/competitive-multiplayer.md) | Players compete head to head, each trying to beat the others |
| [async-multiplayer](genres/async-multiplayer.md) | Players change each other's games without playing at the same time |
| [mmo](genres/mmo.md) | A persistent world shared by many players at once |
| [level-maker](genres/level-maker.md) | Build levels with an editor and play them; the editor is the toy |
| [sandbox](genres/sandbox.md) | An open space of materials and tools to make, break or play with, and no set goal |

Adapted from the Donchitos/Claude-Code-Game-Studios repository, MIT, copyright (c) 2026 Donchitos.
