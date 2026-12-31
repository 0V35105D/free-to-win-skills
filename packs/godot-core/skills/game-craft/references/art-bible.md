# Art direction

A direction settles arguments: when two versions are both fine, it says which one belongs. Write one for this game. Never
pick a house style, and never use the plainest look because nobody said anything.

## The direction, one line each

- **Mood:** the feeling of the screen in a few words.
- **Camera and scale:** view, native resolution, scaling rule (whole numbers for pixels), how tall the hero is on screen.
- **Shapes:** what is round, what is sharp, what is blocky, and what that means (friend, danger, world).
- **Values:** what is brightest and what is darkest. Player and danger own the contrast; the background stays in a narrow band.
- **Palette:** five to seven colours, each with a job (player, threat, ground, reward, accent). Say how light and shadow shift.
- **Detail:** where it goes, and where it is kept out (behind play).
- **Rules:** one pixel density, one outline rule, one shading model.
- **Signature:** one detail no other game here has.

Then two or three tie-breakers: *when X is unclear, choose Y*.

## Per state

| State | Feeling | Light and colour temperature | Energy |
|---|---|---|---|
| exploring, fighting, winning, losing, menu | | | |

States must be tellable apart in a thumbnail.

## Figures

- Every enemy kind and every unit has its own outline at play size. One shape recoloured or resized is one kind.
- The silhouette says what it does: fast, heavy, ranged, harmless.
- The player can be found within half a second in the busiest scene.
- No emoji or font symbols as art, unless the user asked for them.
- Colour never carries meaning alone: add shape, icon, motion or sound.

## References

For each: the one thing taken from it, and what is left alone. A named game guides camera, proportion, mood and light. Its
characters, logos and exact art belong to its owner and are not copied, and the finished picture must not read as that game.

## Asset standards

| Kind | Size at native resolution | Format | Limit | Name |
|---|---|---|---|---|
| character, tile, prop, effect, UI, mesh | | | frames, triangles, texture size | `kind_name_state_01` |

Write down where a wish and a limit disagreed, and which one won.

## Common faults

Smoothing left on for pixel art · a camera between pixels · two pixel sizes on one screen · outlines on noisy meshes · a
borrowed palette without jobs · shadows from two directions · effects brighter than the danger they cover.

## Check it

Take a real capture at play size. Turn it grey: player and danger still stand out. Shrink it to a thumbnail: the state can
still be told. Blur it: the eye lands on the right thing. Taste is the user's verdict.
