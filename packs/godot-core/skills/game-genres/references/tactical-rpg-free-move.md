# Genre: tactical-rpg-free-move

> Party battles without tiles: units move by distance and angle on open ground

- **Family:** Strategy and tactics
- **Matches:** free movement tactics, gridless tactics, tactics without a grid, movement radius, tabletop skirmish
- **Camera:** `strategy`, a map with pan and zoom; `static` when one battlefield fits the window.
- **Enemy variety floor:** 3 kinds in the first slice (a hypothesis, not a measurement)
- **Base sheet:** [tactical-rpg](genres/tactical-rpg.md) still leads goals, enemy intent, growth and the enemy turn. The
  rules here replace everything it says about tiles.

Without a grid the player can no longer count. Every rule below puts the lost certainty back on the screen: what I can
reach, what I can see, what this will hit, and what taking it back restores.

## Defaults

- **path-budget**: A unit has a movement budget in world units, and the cost of a move is the **length of the walked
  path** (with a multiplier on rough ground), never the straight line. Draw the path with the spent and the left
  budget, and stop the unit where the budget runs out. Why: a wall or a swamp then costs what it looks like it costs.
  Break it when: every unit flies or teleports, so the straight line is the path.
- **reach-as-area**: Picking a unit shades the ground it can really reach, holes included, and a second outline shows
  where it could act from. Compute it from the path cost (a flood over a fine grid or the navmesh), not a circle. Why: a
  circle promises ground behind a wall. Break it when: the field has no obstacles, where the circle is exact.
- **body-clearance**: Paths, end positions and overlaps use the unit's body radius: navigation shrinks by it, and two
  bodies never end overlapped. Why: a gap that looks too narrow is too narrow, for everyone. Break it when: units are
  tokens that may stack, and a stack is shown as one.
- **body-edge-range**: Range is measured from body edge to body edge, and the preview line starts and ends on the edges.
  Why: a big unit is not harder to hit for being big, and touching means distance zero. Break it when: every body has the
  same size, where centre to centre reads the same.
- **sight-from-edges**: Line of sight runs from several points on the shooter's edge to several points on the target's
  edge; some clear lines mean partial cover, none means no shot. The hover shows the blocked lines and what blocks them.
  Why: a single centre ray makes a visible shoulder unhittable and a hair-wide gap a perfect shot. Break it when: cover
  is off, and only range matters.
- **template-preview**: An area attack is a shape (circle, cone, line) drawn at its true size on the ground, and every
  unit it touches lights up before the player confirms, friends included. The same shape test decides the preview and
  the hit. Why: the player aims a shape, and nothing outside it is ever hurt. Break it when: the scatter is the point,
  and then the whole possible area is drawn.
- **engagement-zone**: A unit threatens a ring around its body; leaving or crossing an enemy's ring has one stated price
  (a free strike, a stop, or extra cost), and the path preview marks the point where it is paid. Why: without tiles the
  ring is what lets a line of fighters hold ground. Break it when: the game is about ranged fire and movement, where
  zones would only pin units.
- **undo-restores-all**: Taking a move back restores the position, the facing, the budget, the zones already triggered
  and **the navigation state**, meaning the ground the unit occupied and any obstacle it changed. Undo ends at the first
  action that reveals or rolls something. Why: an undo that forgets the blocked ground shows a wrong reach for the next
  unit. Break it when: moves are secret or simultaneous, so nothing may be taken back.

## Feel

- **ghost-first**: Hovering shows a ghost of the unit at its end position, with its sight lines, its targets and the
  enemies that could hit it there; the unit walks only after confirming. Why: continuous ground has endless spots, and
  the ghost makes one of them concrete. Break it when: the game runs in real time with orders on the move.
- **soft-snap**: The ghost snaps lightly to meaningful spots (full cover, just inside range, just outside a threat ring)
  and a modifier key turns it off. Why: the player wants the idea, not the pixel. Break it when: hair-thin placement is
  the skill being tested.
- **same-answer**: The preview and the result come from the same function with the same inputs, on a fixed step. Why: one
  shot that misses after a promised hit costs more trust than ten bad rolls. Break it when: the odds are the point, and
  then the shown odds come from that function.
- **hits-land**: When every attack hits, let the damage carry the drama: show the exact number before, a weighty contact
  on it, and the mark it leaves on armour, walls and streets. Why: with no dice, the consequence is the surprise. Break it
  when: hit chances are in the game, where the shown odds carry the nerve.

## Feel variants

- **skirmish**: Skirmish: four to six units a side, thick cover, short budgets, every step matters.
- **giants**: Giants: huge bodies, long strides, collateral damage to the ground they fight over.
- **duelists**: Duelists: small budgets, strong threat rings, footwork decides who strikes first.

## Pitch choices

- **A turn:** one move and one action, in either order (default) · a pool of points for both · move, act, then spend what
  is left of the budget.
- **Hits:** every attack lands and position sets the damage (default) · odds from cover and range, shown before.
- **Threat rings:** leaving one costs a free strike (default) · entering one stops the unit · none.
- **Ground:** obstacles stay (default) · walls and buildings break and open new lines.
- **What the player sees:** pan and zoom, `strategy` (default) · one battlefield that fits, `static`.

## Later systems

- **Small follow-up:** Height that extends range and sight · Rough ground with its own cost
- **A system of its own:** Terrain that breaks during the battle, with the navigation rebuilt after it · Overwatch along a
  drawn cone · Formations that move as one
- **More of what is there:** More bodies and shapes · Larger fields with several goals
- **Unproven:** An enemy that uses rings and templates together as well as a person does

## In a mashup

Free-movement tactics leads space: budgets, sight, shapes and rings. A deckbuilder leads what an action is, and its cards
carry ranges and shapes. A destruction half leads what breaks, and tactics rebuilds sight and paths after it. A role-playing
half leads growth, and must not hand out budgets that make the rings meaningless.

## Building it

- **Godot 4.8:** query paths with `NavigationServer2D/3D.map_get_path()` and add up the segment lengths. Turn both
  `navigation/world/*_use_async_iterations` settings off and call `map_force_update()` after a unit blocks or frees
  ground, or the next preview reads the old map. Undo restores the obstacle first, then forces the update.
- **Web:** a fine `AStar` grid under the open field is enough; pull the path tight before measuring it.
- **Tests worth having:** cost equals the drawn length; a target behind a wall is out of reach though near; move, undo and
  the reach of every other unit is unchanged; preview set equals hit set for each shape.
