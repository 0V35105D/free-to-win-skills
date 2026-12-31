# Tutorial Video Ingestion Workflow (Class 0, Local Files Only)

Use this workflow whenever the user gives you a local Material Maker tutorial video (and optional `.vtt`, `.srt`, or `.txt` transcript) so you can turn demonstrated graphs and tips into tested, reusable pool entries.

## Step 1: Extract Overview, Keyframes, and Transcript

Remote URLs (`http://`, `https://`, `rtsp://`, `ftp://`) are refused by design (`LocalFileOnlyError`). Ask the user for a local video path if only a URL was provided.

```bash
python3 tools/materials/materials.py ingest extract tutorial.mp4 \
    --out build/ingest_tut --progress --json
```

`--progress` logs each stage to stderr, which helps with long videos.

What gets produced:
- `overview_sheet.png` — timestamped grid for scanning the whole tutorial at a glance
- `overview_page_NN.png` — readable pages of 16 larger tiles, written when the sheet has more than 16 tiles; `overview_pages` in the manifest always lists the images to open
- `keyframes/kf_NNN_MMmSSs.png` — high-resolution (default 1280 px wide) scene-change frames (falls back to uniform sampling if scene detection finds fewer than 4 cuts). When there are more cuts than `--max-frames` (default 32), the kept frames are spread over the full duration. The manifest then has `keyframes_truncated: true`, and `keyframes_total_detected` gives the number of cuts found
- `transcript.txt` / `transcript.json` — normalized `[MM:SS] text` from `--transcript`, a sibling `<stem>.en.vtt/.vtt/.srt/.txt`, or an embedded subtitle stream. Rolling captions (YouTube auto-subtitles) are deduplicated, so each entry holds only its new words
- `ingest_manifest.json` — source SHA-256, duration, resolution, frame list, and next steps

## Step 2: Inspect Graph Nodes and Dense Slider Panels

1. Open every image in `overview_pages` and read `transcript.txt` to mark timestamps where nodes are added, connected, or tuned.
2. Open the matching `keyframes/kf_*.png` files.
3. Whenever slider values or small node titles are blurry, grab a native-resolution frame or tight window:

```bash
python3 tools/materials/materials.py ingest frame tutorial.mp4 \
    --at 94.5 --out build/ingest_tut/zoom_94s.png
python3 tools/materials/materials.py ingest window tutorial.mp4 \
    --start 90 --end 102 --every 2 --out build/ingest_tut/win_90_102
python3 tools/materials/materials.py ingest frames tutorial.mp4 \
    --at 94.5,120,151 --crop 1400,80,500,900 --montage --cols 3 \
    --out build/ingest_tut/sliders --json
```

- `ingest window` stops after `--max-frames` frames (default 24, maximum 500). If that cuts the window short, it prints a warning to stderr, and the JSON has `truncated: true` with `requested_count`, `extracted_count`, and `last_time`. Raise `--max-frames` or `--every`, or continue from `last_time`.
- `ingest frames` takes separate timestamps (`--at` is repeatable). `--crop x,y,w,h` uses source pixels, and `--width` scales down after the crop. `--montage` also writes a labeled `montage.png`, which is useful for following one parameter panel through the tutorial.

## Step 3: Map to Installed Material Maker Nodes

Never guess node names or port indices from memory — tutorials may show older node versions (for example `bricks` vs `bricks3`, or `blend` vs `blend2`).

```bash
python3 tools/materials/materials.py catalog search "<node word>" --json
python3 tools/materials/materials.py catalog inspect <node_type> --json
```

`catalog search` marks old versions as `legacy` and names the replacement in `superseded_by`. `catalog inspect` suggests close matches for an unknown name. Common names from tutorials and their Material Maker 1.8 node types:

| Tutorial name | 1.8 node type |
| --- | --- |
| Uneven Bricks 2 | `bricks_uneven3_2` |
| Multi Warp | `multi_warp2` |
| CustomUV | `custom_uv2` |
| Fill to UV | `fill_to_uv2` |
| Smooth Curvature | `smooth_curvature2` |
| Checkerboard (library preset) | `pattern` with `mix=4` (Xor) and both waves `2` (Square); scale N draws 2N squares |
| Tiles (library preset) | `bricks3` with `row_offset=0` |

`blend` and `blend2` take their inputs in opposite order; see [recipe-authoring](recipe-authoring.md) before replacing one with the other.

## Step 4: Build, Validate, GPU-Bake, and Inspect QA

Construct the `.ptex` using `materials.py graph` (or start from a close recipe), then validate and bake:

```bash
python3 tools/materials/materials.py graph validate build/tut_mat.ptex --json
python3 tools/materials/materials.py bake build/tut_mat.ptex \
    --out build/tut_bake --target all --size 256 --qa --json
```

Open `build/tut_bake/qa/contact_sheet.png` and `build/tut_bake/qa/tile_2x2.png`. Fix wiring, normal strength, roughness contrast, or tiling defects before saving. Record `"provenance": "real_run"` only after a real GPU bake succeeds and QA sheets are inspected.

## Step 5: Save to Project Pool (Default) or Promote to Suite Pool

Store new entries in the target repo's **Project Pool** (`art/materials/pool/`) by default so `.ftw-lock.json` never drifts:

```bash
python3 tools/materials/materials.py recipe add weathered_plaster build/tut_mat.ptex \
    --title "Weathered Plaster" \
    --category wall \
    --description "Layered plaster with cracks and damp edge roughness breakup." \
    --tag plaster --tag wall --tag tutorial \
    --tweak albedo_col.gradient --tweak normal_out.strength \
    --provenance real_run \
    --source-kind video_tutorial \
    --source-title "Tutorial Title" \
    --creator "Creator Name" \
    --timestamp "01:34-06:10" \
    --source-sha256 "<sha256 from ingest_manifest.json>"

python3 tools/materials/materials.py tips add crack-warp-order \
    --category "Graph Authoring" \
    --text "Apply low-frequency warp before colorizing height cracks so edges stay cohesive." \
    --tag warp --tag cracks \
    --source-kind video_tutorial \
    --source-title "Tutorial Title" \
    --creator "<channel or author>" \
    --timestamp "04:12"
```

## Step 6: Promote Reusable Entries Into Free to Win Suite Pool

When a recipe or tip belongs across all future projects, run inside the `free-to-win-skills` source repository (suite writes via `recipe promote`, `tips promote`, `ingest sync-docs`, or `--suite` are refused inside installed game projects):

```bash
python3 tools/materials/materials.py recipe promote weathered_plaster --from-pool <project>/art/materials/pool
python3 tools/materials/materials.py tips promote crack-warp-order --from-pool <project>/art/materials/pool
```

`recipe promote` copies and re-validates the recipe into the Suite Pool (`tools/materials/recipe_pool/`); `tips promote` promotes the tip and automatically runs `ingest sync-docs` to regenerate `references/tips.md`.

## Privacy & Attribution Rules

- Store only the tutorial title, creator handle/name, timestamp, and video SHA-256 — never local absolute paths, emails, or API keys (`pool.py` enforces this check and refuses violations).
- Paraphrase tips concisely in your own words; credit the creator and timestamp.
