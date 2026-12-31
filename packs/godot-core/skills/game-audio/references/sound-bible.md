# Sound bible

Copy the parts this game needs. Mark guesses with *(guessed)*. Numbers are starting points.

## 1. Character

- **In three words:** <dry, close, wooden>
- **Made of:** <materials and instruments that belong> · **Never:** <what doesn't>
- **Loudest moment, quietest moment:** <name both; without a quiet one there is no loud one>
- **References:** <the one quality taken from each, and what is left alone>

## 2. Events

| Event | Priority 1 to 5 | Per minute | Sound in words | Variations | Voices at once, then | Bus | What one sees |
|---|---|---|---|---|---|---|---|
| player is hurt | 1 | 2 | short, dull, close | 3 | 1, restart | SFX | red edge on the side it came from |
| enemy winds up behind the player | 1 | 4 | rising scrape | 3 | 2, drop the farthest | SFX | arrow at the edge |
| main attack | 2 | 60 | light snap | 5 | 3, drop the oldest | SFX | swing |
| coin | 2 | 40 | bright tick, pitch climbs in a row | 3 | 3, drop the new one | SFX | counter jumps |
| button focus | 4 | 20 | soft tap | 3 | 1, restart | UI | focus frame |
| wind | 5 | loop | broad, slow | 1 | 1 | Ambience | grass moves |

The rows are examples. Priority: 1 danger, 2 player, 3 enemies, 4 interface, 5 ambience.

**Families:** sounds of one kind share a material, and rank goes up with length, depth and layers. The player can tell friend from
enemy with closed eyes.

## 3. Music

| State | Energy | Changes to it when | How | Leaves |
|---|---|---|---|---|
| exploring | low, with gaps of 10 to 15 s | no threat for 5 s | on the next bar, 1 to 2 s fade | when a fight starts |
| fighting | full within 3 s | first hostile act | on the next beat | 5 s after the last enemy |
| won, lost | short figure | at once | cuts the rest | back to exploring |

- Loops without an audible seam, two to four minutes, or layers that come and go.
- Don't flip between states on every small change: wait before going back down.

## 4. Mix

| Bus | Level against effects | Steps back for |
|---|---|---|
| Voice | +3 dB | nothing |
| SFX | 0 dB | voice, 3 dB |
| UI | −6 dB | nothing |
| Music | −9 dB | voice 8 dB, danger 4 dB |
| Ambience | −15 dB | everything |

- Limiter on the master at −1 dB. Loudness over a typical session near −16 LUFS, lower for phones held in a quiet room.
- Ducking: 50 ms down, 300 ms back.
- Check on phone speakers, cheap headphones and in mono. Low danger sounds vanish on a phone: add something in the middle range.

## 5. Files

| Kind | Format | Notes |
|---|---|---|
| short effects | WAV, 16 bit, 44.1 or 48 kHz, mono when placed in the world | starts within 5 ms, ends in silence |
| music, long ambience | Ogg Vorbis, stereo | loop points and tempo set at import |
| voice | Ogg Vorbis, mono | one file per line, named by the line's key |

Name: `kind_thing_action_01`, for example `sfx_sword_hit_01.wav`. Peaks at −3 dB, one loudness per family.

## 6. Access

- [ ] each event of priority 1 and 2 has something to see, with a direction where it matters
- [ ] subtitles with speaker, and important sounds in brackets
- [ ] separate sliders, a mono switch, no sudden loud sound without a setting
- [ ] a full level was played muted, and the player knew what hit them

## 7. Where it comes from

| File | Origin | Licence | Changed |
|---|---|---|---|
