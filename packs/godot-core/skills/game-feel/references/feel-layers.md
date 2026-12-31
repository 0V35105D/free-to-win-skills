# Feel layers

Values are starting points at 60 frames per second (1 frame = 16.7 ms). Store seconds, not frames, or the feel changes with the
frame rate.

## From complaint to layer

| They say | Look at first | Then |
|---|---|---|
| "laggy", "it ignores me" | control: time from press to the first visible change | forgiveness: no input buffer |
| "slippery", "like ice" | control: time to stop, turn speed | simulation: friction in the air |
| "floaty" | simulation: gravity on the way down, time at the top | control: jump can't be cut short |
| "stiff", "robotic" | control: no acceleration at all | juice: nothing anticipates or follows |
| "unfair", "I pressed it!" | forgiveness: buffer, coyote time, hitbox larger than the picture | control |
| "weak", "like hitting air" | juice: sound, hit-stop, reaction of the target | simulation: no knockback |
| "too much", "I can't see" | juice: caps | lower the frequent effects first |
| "tiring" | juice: the most frequent sound and shake | camera |

## 1. Control

| Value | Start | Too low | Too high |
|---|---|---|---|
| Press to first visible change | 50 ms or less | | feels like someone else is playing |
| Time to full speed | 0.05 to 0.2 s | digital, stiff | heavy, late |
| Time to stop | 0.05 to 0.15 s | | ice |
| Turning round | 1.5 to 2 times the normal acceleration | drifts past the edge | |
| Stick dead zone | 0.15 to 0.25, rescaled after it | drifts by itself | small moves vanish |

- React on the press, not the release. Start the animation at the frame that shows the action, and put the wind-up into a
  heavier move on purpose.
- Say for each move whether it can be cancelled, by what, and from when.
- Read input in the simulation step, and never lose a press that came and went between two steps.

## 2. Simulation

| Value | Start | Changes |
|---|---|---|
| Gravity falling | 1.5 to 2.5 times rising | float against weight |
| Gravity near the top | 0.5 to 1 times | time to aim a landing |
| Released early | upward speed times 0.4 to 0.5 | short hop |
| Fastest fall | about 1.5 times the jump speed | readable landings |
| Air control | 0.6 to 1 times the ground | commitment |

- Pick jump height and time to the top, then compute: `gravity = 2 * height / time^2`, `speed = 2 * height / time`.
- Fixed step. Smooth with `1 - exp(-rate * delta)`, never with a constant share per frame.
- Masses, speeds and distances follow one scale, so that a heavy thing is heavy everywhere.

## 3. Forgiveness

| Help | Start | How | Too much |
|---|---|---|---|
| Input buffer | 100 to 200 ms | remember the press, use it as soon as it is allowed, then forget it | acts long after the player changed their mind |
| Coyote time | 4 to 6 frames (67 to 100 ms) | a jump still counts just after the edge | jumping on air shows |
| Corner help | 2 to 6 px, or 5 % of the body | slide round the corner that clipped the head | teleporting |
| Hurtbox | 70 to 90 % of the picture | near misses are misses | hits don't count |
| Own attacks | 100 to 120 % of the picture | near hits are hits | hits from nowhere |
| Aim help | slow down near a target, bend slightly | fitted to the device | aims by itself |
| Hit-stop | 3 to 10 frames (50 to 167 ms) | freeze attacker and target on contact | stutters |

- **Hit-stop per event:** light 3 frames, heavy 6, finishing blow 10. Cap the total, for example 10 frames in any half second, and
  give fast weapons less. Inputs during the freeze go into the buffer.
- Use each buffered press once, and clear it when the state changes for good (death, a menu).
- Help applies to everyone in a contest, or is said openly.

## 4. Juice

Per event, choose from these, in this order. Two or three together are enough.

1. **Sound** on the frame of contact, with variations.
2. **The target reacts:** flash of 80 to 120 ms, knockback, recoil pose.
3. **Particles** in the direction of the force.
4. **Shake:** keep one value `trauma` from 0 to 1. Hits add 0.2 to 0.6 and it is clamped at 1. Shift the camera by
   `trauma^2` times the largest offset, and let it fall by 1 to 2 per second. In 3D rotate rather than shift.
5. **Numbers, trails, colour, zoom.**

| Event | How often | Budget |
|---|---|---|
| step, small pickup | all the time | a sound, one small motion |
| hit | often | sound, flash, short hit-stop |
| kill, big pickup | now and then | adds particles, light shake |
| boss, rare drop, end of level | rarely | everything, once |

- Everything eases: nothing important starts or stops linearly, apart from real speeds.
- Sound and picture within 50 ms of each other. Rumble with them or not at all.
- In menus: hover 100 to 200 ms, press immediately, never a wait before the next input counts.
- The last moment of a run gets more than any moment before it.

## Tests for the measurable part

- **Buffer:** press N ms before landing. Inside the window it jumps once; outside, not at all; never twice.
- **Coyote:** leave the edge, press after 4 frames (jumps) and after 12 (doesn't).
- **Frame rate:** same input at 30, 60 and 144 drawn frames gives the same end position on a fixed step.
- **Cap:** 20 hits in one step: trauma is at most 1, and the freeze is at most the cap.
- **Off switch:** with shake at 0 the camera offset is exactly 0.

Each of these can pass while the game still feels wrong. The last word is the player's.
