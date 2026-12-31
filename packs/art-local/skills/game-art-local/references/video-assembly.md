# Reviewing and cutting video

Needs `ffmpeg` and `ffprobe`. Only existing local files are opened; URLs and remote playlists are refused.

## Look

- Start with `--every 2` for the whole take, then `--every 0.25` around the interesting part.
- The label is the time of the frame on screen at that moment. ffmpeg's default sampling picks a frame from the
  middle of each interval, so labels would be wrong by up to half an interval; the tool uses `round=up`.
- `--start` moves back to the nearest real frame, and the labels follow.
- `first-frame` finds the first frame that is bright and busy. If there is none in the first 90 s it fails with
  `NoFrameFound`. Dark games often need a manual look instead. Do not treat a failure as time 0.

## Recording for a cut

Use the same seed and input script each time so a take can be repeated. Hide debug text and the cursor. Record
at the final size and frame rate, with game sound.

## Edit list

```json
{
  "size": [1920, 1080], "fps": 30, "fade_out": 0.8, "clip_volume": 0.7,
  "theme": {"accent": "#B6FF3B", "font": "fonts/title.ttf"},
  "transition": {"type": "fade", "duration": 0.3},
  "music": {"path": "music.ogg", "volume": 0.5},
  "segments": [
    {"clip": "take1.mkv", "in": 24.2, "dur": 3.0},
    {"clip": "take1.mkv", "in": 61.0, "dur": 4.0, "title": "Climb the flooded shaft"},
    {"clip": "take2.mkv", "in": 8.5, "dur": 2.0, "speed": 0.5, "transition": {"type": "cut"}},
    {"card": {"title": "Your Game", "sub": "Out this spring"}, "dur": 2.5}
  ]
}
```

- Paths are relative to the JSON file. Unknown keys are errors, so a typo cannot be ignored.
- `dur` is time on screen. With `speed` 2, a 3 s segment uses 6 s of the take.
- A transition belongs to the segment it leads into and overlaps both, so it shortens the total by its length.
- `fill` handles other aspect ratios: `blur` (default), `crop` or `pad`.
- Titles are one line. Set `theme.font` for scripts the built-in font lacks, and check the font's licence.
- An existing output file is never replaced.

## A trailer that works

- Open on the best moment. Reach real gameplay within 3 seconds.
- 3-5 seconds per clip, one idea each, 30-60 seconds in total.
- Titles name what the player does. They do not explain how it was made.
- Keep game sound; music sits under it. End on the name and where to find it.
- Everything shown must be in the game. Use only music, fonts and footage you may publish.
- Look at a contact sheet of the finished file before sharing it.
