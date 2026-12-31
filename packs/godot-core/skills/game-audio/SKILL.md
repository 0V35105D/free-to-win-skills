---
name: game-audio
description: "Game sound: a sound bible, SFX lists, mix priority, polyphony, variations, ducking, and a visual cue for each sound that matters. Godot 4.8 and Web Audio."
---

# Game audio

Sound tells the player what matters before the picture does. Decide first which sound wins, then how each one sounds.

## Priority

When sounds compete, the higher one stays and the lower ones step back or are not played:

**1. danger to the player → 2. the player's own actions → 3. enemies, nearest first → 4. interface → 5. ambience**

Speech counts as danger while it carries something the player must know. Music sits under all five and gives way to speech and
danger.

## Work

1. **List the events, not the sounds:** everything the player does, everything that can hurt, every change of state. Note how
   often each one happens per minute.
2. **Fill in the sound bible** ([sound-bible.md](references/sound-bible.md)): the character of the sound in a few words, then a row
   per event. Skip the parts this game has no use for.
3. **Build the riskiest five first:** the main verb, the hit, being hurt, the danger warning, the win. With these five the game
   already has a voice.
4. **Mix with everything playing,** at the busiest moment, on small speakers.
5. **Ask the user to listen.** Say exactly which moment to play and what to listen for.

## Rules

- **More than three times a minute needs at least three variations,** never the same one twice in a row, with a little random pitch
  (±5 %) and volume (±1.5 dB).
- **Limit voices per event.** Twenty coins in one step are three sounds, not twenty. Say what happens at the limit: drop the
  oldest, drop the new one, or raise the pitch.
- **Every sound that matters for play has something to see,** with direction and urgency: an icon, a flash at the edge, a
  subtitle. The game can be won muted.
- **On the frame of the event.** Trim silence at the start of short effects. More than 50 ms late reads as broken.
- **Separate sliders** for master, music, effects, voice and interface, each down to silence. Nothing startles without warning.
- **Silence is a sound.** Leave gaps in music and ambience, or nothing can stand out.
- **Sources:** write origin and licence of every file into the project's asset list. A sound the project can't prove a right
  to doesn't go in. Generating with a paid service is the user's own step, never the agent's.

## Godot 4.8

- Overlapping plays of one event: `max_polyphony` on one player (default 1; at the limit the oldest is cut off). `play()` in a loop
  with the default cuts each sound short.
- Variations: `AudioStreamRandomizer` as the stream. `random_pitch` is a factor, 1.05 for ±5 %; its playback mode avoids repeats.
- Buses: `Master` ← `Music`, `SFX`, `Voice`, `UI`, `Ambience`. Duck with `AudioEffectCompressor.sidechain` on the music bus, and put
  `AudioEffectHardLimiter` on `Master`.
- Button sounds are theme items; `audio/buses/gui_theme_bus` sends them to the `UI` bus.
- Hit-stop through `Engine.time_scale` does not slow sound, which is usually what you want.
- Code and music systems: the `audio` reference of the `game-godot` skill.

## Web

- A browser plays nothing before the first click, tap or key. Create or `resume()` the `AudioContext` there, and don't queue what was
  missed.
- One decoded `AudioBuffer` per sound, a new `AudioBufferSourceNode` per play, through a gain node per bus. Count running
  sources per event for the voice limit.
- Schedule on `audioContext.currentTime`, not with timers. Simple effects can be made from an `OscillatorNode` and a gain
  envelope that starts and ends near zero, or it clicks.
- Godot on the web uses sample playback by default, which skips bus effects: check ducking there separately.

## Evidence

| The agent can check | Only a listener can |
|---|---|
| every event has a sound, a bus, a limit and a visual cue | whether it sounds good, or fits |
| files exist, start without silence, don't clip | whether the danger is heard in the noise |
| the event triggers the player once | whether it gets on their nerves after ten minutes |

Headless Godot runs without a sound device, so everything about how it sounds is `NOT ASSESSED` until someone listened.

## Report

Events without a sound, sounds without a visual cue, frequent events with fewer than three variations, missing voice limits,
files without a licence. Then: `Listened to: <by whom, when, their words> | NOT ASSESSED`.
[INDEX.md](references/INDEX.md) lists the references.
