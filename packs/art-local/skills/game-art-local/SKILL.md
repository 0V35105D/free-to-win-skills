---
name: game-art-local
description: Free local media tools - ComfyUI images from a local checkpoint with licence records, plus ffmpeg contact sheet, playtest clip and trailer cuts.
---

# Local Art and Video (Class 0: this machine, $0)

Two command-line tools in `tools/art_local/`. Neither can reach another host, and neither needs a key.

| Need | Tool | Details |
| --- | --- | --- |
| Concept, texture or sprite source from a local model | `comfy.py` | [comfy-local](references/comfy-local.md) |
| See what is in a recording | `video.py contact` | [video-assembly](references/video-assembly.md) |
| Skip loading screens | `video.py first-frame` | same |
| Cut a trailer or a before/after clip | `video.py compile` | same |

## Images

```bash
python3 tools/art_local/comfy.py status
python3 tools/art_local/comfy.py image "mossy stone wall, seamless, top light" \
    --checkpoint base.safetensors --models models.json --name wall --seed 7
python3 tools/art_local/comfy.py run workflow_api.json --models models.json --set 3.seed:=42 --name wall_b
```

1. The user starts ComfyUI. If `status` fails, say so and stop; do not install models yourself.
2. `models.json` must list path, licence and commercial use for every model the workflow loads. Ask the user
   when a licence is not known, or record `unknown`.
3. Results and `comfy_manifest.jsonl` land in `assets/gen/`. Existing files are never replaced.
4. Open the image before using it. Clean sprites and tiles with the 2D art tools, not by generating again.

**$0 is not the same as commercially usable.** A free model can forbid commercial use. Before an image goes into
a game that will be sold, its manifest line must say `"commercial_use": "yes"`. If it says `no` or `unknown`,
treat the image as reference only and tell the user.

A `PaidNodeError` means the workflow calls a paid service. Remove that node, or use the Class-1 quote flow. Do
not look for a way around it.

## Video

```bash
python3 tools/art_local/video.py contact take.mkv sheet.png --every 2
python3 tools/art_local/video.py contact take.mkv zoom.png --start 20 --end 24 --every 0.25
python3 tools/art_local/video.py first-frame take.mkv
python3 tools/art_local/video.py compile edit.json trailer.mp4 --preview
```

1. Make a contact sheet and **open it**. Each label is the exact time of the frame under it.
2. Zoom in on the moments you want, then write in and out points into the edit list.
3. Compile with `--preview`, make a contact sheet of the result, fix it, then render the full version.

A contact sheet shows what happened on screen. It does not show how the game feels; only the user judges that.

## Exit codes

`0` done. `1` a named error on stderr (`RemoteHostError`, `NoFrameFound`, ...). `2` wrong arguments. A failed
command writes no result, so never report one.

## References

[references/INDEX.md](references/INDEX.md)
