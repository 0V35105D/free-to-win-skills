# Genre: real-time-strategy

> Gather, build a base and command an army in real time

- **Family:** Strategy and tactics
- **Matches:** RTS, real-time tactics
- **Camera:** `strategy`, an angled pan and zoom with edge pan; `topdown` for a flat 2D map.
- **Sources:** keys such as `[s01]` resolve in [sources.md](../sources.md)

Keep clever real-time opponents for later: units follow plain orders a first slice can hold: move, gather,
attack what comes in range; the enemy sends waves on a timer.

## Defaults

- **enemy-waves**: The enemy base sends waves on a timer, the first one early, each bigger, with a warning
  before each one, and destroying its base wins. Why: pressure comes on a rhythm the player can prepare for,
  and a hard fight that is won in the end. Break it when: two sides race to build, which needs a real-time AI.
  [s49], [s05]
- **unit-counters**: A few kinds of unit, each told apart by its shape, beat each other in a loop, and each
  counter wins clearly. Why: an army is a choice, and a fight is won by the right mix. Break it when: one kind
  of unit, where numbers win. [s50], [s05]
- **orders-obeyed**: A unit does what it was told and never overrides an order on its own, and workers walking
  to and from a resource pass through each other instead of jamming. Why: the player commands, and the economy
  runs without babysitting. Break it when: units with minds of their own are the point, a game of unruly
  troops. [s62], [s66]

## Feel

- **order-answers**: Every order answers at once: a marker where you clicked, a ring under the selected units
  and a short reply, a voice or a chirp. Why: the player knows the order was heard, even in a crowd. Break it
  when: orders are given only while paused, a slow command game.
- **under-attack**: A fight off screen sounds an alert and pings the small map in the corner where it is, and
  one key jumps the view there. Why: the player never loses a base they could not see. Break it when: the
  whole map fits the window.
- **skill-in-the-fight**: A few units handled well beat a bigger crowd left alone: a fast unit can hit and
  step back, and a hurt one pulled out of the fight lives. Why: the player wins by how they use an army, not
  only by what they built. Break it when: armies fight on their own once sent, a game of planning only. [s06]

## Feel variants

- **buildup**: Build-up: a calm start, a growing economy, one big army for a final push.
- **hold**: Hold out: no base to destroy, a base to keep through bigger and bigger waves until the timer ends.
- **squad**: Squad: no base, a handful of units with their own skills, a map to cross.

## Pitch choices

- **Economy:** workers gather and the base trains (default) · income from points held on the map · none, a set
  army.
- **The enemy:** a base that sends bigger waves on a timer (default) · survive until a timer runs out · a
  scripted rival that builds along a set plan.
- **Army size:** a small army the player can follow (default) · a handful of named units with skills · crowds
  of tiny units.
- **What the player sees:** angled pan and zoom, `strategy` (default) · flat from above, `topdown`.
- **Feeling:** the player feels in command by breaking a wave with an army built for it, because the wave was
  seen coming and the units did exactly as told.

## Later systems

- **Small follow-up:** Fog of war and scouting · Upgrades researched at buildings · Hero units with skills ·
  Battle sound that changes with distance and place
- **More of what is there:** Sides with their own units and timing · A campaign of missions with a story
- **Unproven:** An enemy that scouts, adapts and builds like a player · Units that find their way as a group
  and hold formation
- **Needs a server:** Online matches and ranking

## In a mashup

The RTS leads the economy loop, the orders and the camera. Tower defense leads a base held by placed defences,
and the RTS leads the army that goes out. A city builder leads the base's layout and services. A tactics half
leads slow, careful moves, and the game pauses for orders. A MOBA leads one hero in the middle of the army.
