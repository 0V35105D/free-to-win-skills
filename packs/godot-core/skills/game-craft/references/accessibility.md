# Accessibility

Decide the tier at the start. Most of it is free in the beginning and expensive at the end.

| Tier | Contains |
|---|---|
| Basic | remappable controls, subtitles, separate volumes, pause anywhere, text sizes below, nothing by colour alone |
| Standard | Basic, and toggle instead of hold, UI scale, contrast option, shake and flash off, difficulty or assist options, full keyboard and gamepad menus |
| Comprehensive | Standard, and one-handed layouts, timing scale, visual cues for all gameplay sound, screen reader for menus |
| Exemplary | Comprehensive, and tested with disabled players, who were paid and listened to |

Name the tier in the brief. Everything of a tier is in, or the tier is not reached.

## See

- At 1080p: menu text 24 px, HUD 20 px, subtitles 32 px with 7 to 1 contrast on a backing. UI scale 75 to 150 %.
- Every colour signal also has a shape, icon, pattern, text or sound. Test with a colour-blindness filter and in grey.
- At most three flashes per second, never full screen red. Shake, flashes, motion blur, bobbing and field of view are adjustable.

## Hear

- Every sound that matters for play has something to see: direction, kind and urgency.
- Subtitles name the speaker and important sounds, and are on or asked about at first launch.
- Separate volumes for music, effects, voice and interface. A mono option.

## Move

- Every action can be remapped, on every device. No action needs two hands at once without an alternative.
- Each hold has a toggle. Each fast repeat has a hold. Each drag has a click-click.
- Timing windows scale from 0.5 to 3 times. Aim help and auto-run where they fit.
- Dead zones and sensitivity are adjustable.

## Understand

- Text never leaves by itself in under five seconds. Dialogue waits for the player.
- The current goal can be read again at any time. Tutorials can be repeated.
- Plain words first, colour second. One new thing at a time.

## In Godot 4.8

`Control.accessibility_name` and `accessibility_description` feed the screen reader (experimental). `focus_mode` and
neighbours decide keyboard and gamepad order. `InputMap` holds remapped actions. Look names up with the `game-godot` skill.

## Check it

| Test | How |
|---|---|
| No mouse | play from launch to the end of the first level with a keyboard, then a gamepad |
| No sound | play a fight muted: did you know what hit you? |
| No colour | the same in grey |
| Largest text, longest language | nothing is cut or overlaps |
| One hand | the first level |

What was not tried is `NOT ASSESSED`. A tier is claimed only after its tests.
