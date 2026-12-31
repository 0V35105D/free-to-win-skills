# Genre: shoot-em-up

> One craft dodges and fires across a scrolling screen

- **Family:** Shooters
- **Matches:** shmup, bullet hell, danmaku, scrolling shooter
- **Camera:** `static`: the screen holds still and the stage scrolls past; `follow2d` for a stage the craft
  flies through freely.
- **Enemy variety floor:** 4 kinds in the first slice (a hypothesis, not a measurement)
- **Sources:** keys such as `[s01]` resolve in [sources.md](../sources.md)

## Defaults

- **waves-then-boss**: One stage of enemy waves, each new or a little harder, never a sudden spike, then a
  boss with a named bar whose named attacks change as it weakens. Why: the stage builds to a peak the player
  sees coming. Break it when: an endless score attack, waves until the last life. [s40], [s69]
- **readable-patterns**: Enemy shots come in a few bright colours drawn over every effect, each pattern leaves
  a way through, and no spot on the screen is safe from all of them. Why: a hit comes from a misread, never
  from a shot the player could not see or a wall with no gap. Break it when: a few slow shots, where there is
  nothing to read. [s40], [s10], [s15]
- **graze-pays**: Passing close to a shot without touching it scores, with a spark and a tick, so flying near
  danger is worth it. Why: the player is paid for the risk they take. Break it when: score does not matter, a
  gentle shooter about surviving. [s14]

## Feel

- **tiny-hitbox**: Only a small core at the centre of the craft can be hit, and enemy shots are bright and
  drawn on top of everything. Why: a near miss looks like one, so a dense pattern is something to thread.
  Break it when: few, slow shots, a gentle shooter where the whole craft is fair to hit. [s51]
- **steady-stream**: Holding fire shoots a steady stream, and the craft moves the moment a key is pressed and
  stops when it is let go. Why: the hands stay free for dodging, and the craft goes exactly where the player
  meant. Break it when: shots are few and charged, a game about timing each one.
- **blink-on-respawn**: After a hit the craft comes back where it was, blinks and cannot be hurt for a moment,
  and the bullets near it vanish. Why: one mistake costs one life, never two in a row, and never a stretch to
  replay. Break it when: one hit ends the run on purpose, a one-life score attack. [s68], [s52]

## Feel variants

- **classic**: Classic: a few aimed shots at a time, enemies in set formations, power-ups that carry the run.
- **bullet-hell**: Bullet hell: dense, patterned walls of shots, a tiny core, a slow key to weave through.
- **score-chase**: Score chase: quick chains of kills raise a multiplier, so you fly close and fast.

## Pitch choices

- **Direction:** scrolls upward, the craft at the bottom (default) · scrolls sideways · one screen where the
  enemies come to you (the `arcade-classic` sheet).
- **Shot:** pickups that power it up (default) · a colour switch that absorbs shots of your colour · weapons
  picked before the stage.
- **Dodging:** a tiny core (default) · a slow key that also shows the core, for dense bullet hell.
- **Failure:** a few lives, then game over (default) · a health bar and checkpoints · one life, for a score
  attack.
- **Feeling:** the player feels clutch survival by threading a gap in a wall of bullets, because the core is
  tiny and the bomb is there if it fails.

## Later systems

- **Small follow-up:** Two players on one screen · Ships with different shots, picked at the start · A
  high-score table with initials · A playable credits finale
- **A system of its own:** Score systems: grazing, chains and rank
- **More of what is there:** Several stages, each with its own boss
- **Needs a server:** Online leaderboards

## In a mashup

The shoot-em-up leads the craft, the shots and the patterns, and keeps aim and threats readable as anything
else grows. A roguelite leads the run and the upgrades between stages, and combinatorial pieces lead the
build. Rhythm leads timing, and patterns fire on the beat. A survivors-like leads the build and the horde, and
the shoot-em-up keeps the aimed fire. A story leads the scenes between stages.
