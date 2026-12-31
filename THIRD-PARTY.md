# Third-party sources

Audited and pinned 2026-12-25/2026-12-26. Adapted or rewritten material and verbatim licence notices included in this repository are recorded below with exact pinned 40-char commit SHAs, file lists, and full licence texts.

Permissive licences only (MIT, Apache-2.0, BSD). Do **not** vendor GPL-3.0 code, commercial franchise demo media, branded prompts, or unpermitted verbatim quotes.

| Source | Commit | Licence & Copyright Notice | Status |
| --- | --- | --- | --- |
| [0V35105D/reticle](https://github.com/0V35105D/reticle) | `b3e680aded5c0bdd8091789766d07bfce27d7aed` | MIT — `Copyright (c) 2026 0V35105D` | Not copied (ideas/tokenizer/eval patterns; Reticle stays external) |
| [shanraisshan/claude-code-best-practice](https://github.com/shanraisshan/claude-code-best-practice) | `82e4896eadffe4c72841c68def3e1b72cd68f3e3` | MIT — `Copyright (c) 2025-2026 Shayan Rais` | Not copied (checklist & progressive-disclosure ideas only) |
| [Donchitos/Claude-Code-Game-Studios](https://github.com/Donchitos/Claude-Code-Game-Studios) | `abc0de79d6ceb0b5d7aa693945849b3937afbe6a` | MIT — `Copyright (c) 2026 Donchitos` | Adapted/rewritten (`game-genres`, `game-craft`, `game-balance`, `game-playtest`, `game-feel`, `game-audio`) |
| [rondorkerin/gamestack](https://github.com/rondorkerin/gamestack) | `0419358df31455e63820bdd89f3c5b446665f604` | MIT — `Copyright (c) 2026 Arcos Labs` | Ideas only (`game-feel` layer order, corrected balance formulas) |
| [0x0funky/agent-sprite-forge](https://github.com/0x0funky/agent-sprite-forge) | `8f9be52a3afd8e446cb408cf801ceec2ae6b8e7c` | MIT — `Copyright (c) 2026 0x0funky` | Adapted (`tools/art2d/`; verbatim MIT copy at `tools/art2d/LICENSE-agent-sprite-forge.txt`) |
| [arjun988/blender-skills](https://github.com/arjun988/blender-skills) | `7b6c2b12b00c9774d4e504f785db32ce9761f250` | MIT — `Copyright (c) 2026 blender-skills contributors` | Adapted/rewritten (`tools/art3d/budgets.json`, `game-art-3d`; titles/decals scrubbed) |
| [rehan-remade/universal-modder](https://github.com/rehan-remade/universal-modder) | `a34eae75732d7fd5e7810abde188063e72829525` | MIT — `Copyright (c) 2026 Rehan and universal-modder contributors` | Patterns; adapted (`tools/art_local/`, `game-art-local`) |
| [EL4CTEO/godot-skills](https://github.com/EL4CTEO/godot-skills) | `8da5d1602949421bc4d01958a8382d0a3801976a` | MIT — `Copyright (c) 2026 EL4CTEO` | Adapted (`packs/godot-core/skills/game-godot/`, GdUnit4 stripped, typing/offline patches) |
| [mrdoob/three.js](https://github.com/mrdoob/three.js) | `7e89746a687bb88271253698fa108b1dd59825d0` | MIT — `Copyright © 2010-2026 three.js authors` | Licence notice only in `tools/web_proto/templates/three/public/THIRD-PARTY-NOTICES.txt` (r187 / 0.187.0) |
| [Aureliolo/gdharness](https://github.com/Aureliolo/gdharness) | `d90d14b971d9b418257a792e33eb1eaf06b4bb47` | MIT — `Copyright (c) 2025 Solomon Elias, (c) 2026 HaD0Yun, (c) 2026 Aurelio Amoroso` | Audited & rejected — clean-room Mode A driver built instead |

## Excluded Non-Permissive Tools

- **`mcp-for-blender` (`blender-mcp` >= 2.0.0):** Switched from MIT to **GPL-3.0** on 2026-11-29. Never vendor or copy into this repository; the docs describe an optional local opt-in only.

## Adapted Material & Verbatim Licences

### 1. `EL4CTEO/godot-skills` (`8da5d1602949421bc4d01958a8382d0a3801976a`)

All adapted/changed (no verbatim file copies), under `packs/godot-core/skills/game-godot/`:
- From `skills/godot-core/scripts/`: `scripts/_godotx.py`, `scripts/scene_edit.py`, `scripts/scene_edit.gd`, `scripts/project_inspect.py`, `scripts/api_lookup.py` (single `_godotx.py`, offline-default `api_lookup.py`, typed `scene_edit.gd` preserving `uid://` and refusing silent overwrite).
- From `skills/godot-gdscript/scripts/`: `scripts/gd_check.py`, `scripts/gd_check.gd`.
- From domain pack `SKILL.md` and `references/*.md`, into `references/`: `2d.md`, `3d.md`, `animation.md`, `architecture.md`, `audio.md`, `cli.md`, `export-platforms.md`, `game-feel.md`, `gdscript.md`, `input.md`, `narrative.md`, `navigation-ai.md`, `performance.md`, `physics.md`, `procedural.md`, `shaders-vfx.md`, `ui.md`, `whats-new.md` (GdUnit4 stripped, updated for Godot 4.8).

```text
MIT License

Copyright (c) 2026 EL4CTEO

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
```

### 2. `Donchitos/Claude-Code-Game-Studios` (`abc0de79d6ceb0b5d7aa693945849b3937afbe6a`)

All adapted/rewritten (verbatim manual/interview quotes dropped), under `packs/godot-core/skills/`:
- From `.claude/genres/` (`chipsets/*.md`, `chipsets.yaml`, `mashups.md`, `sources.md`), into `game-genres/references/`: 69 `genres/*.md` sheets, `tactical-rpg-free-move.md`, `mashups.md`, `sources.md`, `INDEX.md`.
- Rewritten from templates and skills: `SKILL.md` and `references/` of `game-craft`, `game-balance`, `game-playtest`, `game-feel`, and `game-audio`.

```text
MIT License

Copyright (c) 2026 Donchitos

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
```

### 3. `rondorkerin/gamestack` (`0419358df31455e63820bdd89f3c5b446665f604`)

Ideas only (no file copied; balance formulas corrected):
- `packs/godot-core/skills/game-feel/SKILL.md` and `packs/godot-core/skills/game-feel/references/feel-layers.md`.
- Checks in `tools/design_math/balance.py`.

```text
MIT License

Copyright (c) 2026 Arcos Labs

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
```

### 4. `mrdoob/three.js` (`7e89746a687bb88271253698fa108b1dd59825d0`)

No source copied; licence notice only for generated Three.js web prototypes:
- `tools/web_proto/templates/three/public/THIRD-PARTY-NOTICES.txt` (r187 / 0.187.0; copied into `dist/` on build).

```text
The MIT License

Copyright © 2010-2026 three.js authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
```

### 5. `0x0funky/agent-sprite-forge` (`8f9be52a3afd8e446cb408cf801ceec2ae6b8e7c`)

Verbatim licence copy: `tools/art2d/LICENSE-agent-sprite-forge.txt`. All `src/` demo art, `tests/fixtures/real/`, and franchise prompts excluded.

Adapted and changed under `tools/art2d/`:
- `core/colour.py`, `core/regions.py`, `core/resample.py`
- `codeart/pixelspec.py`, `codeart/autotile.py` (from `codeart2d`)
- `matte/key.py` (`forge_matte`)
- `pixelgrid/snap.py` (`forge_pixelgrid`)
- `sheet/qc.py` (`sheet_qc`), `sheet/locality.py` (`edit_locality_check`)
- `motion/register.py` (`register_clip`), `motion/loop.py` (`gait_loop`)
- `mapping/geometry.py`, `mapping/bundle.py`, `mapping/nav.py`, `mapping/layout.py` (`forge_nav`, `map_bundle`, `map_nav`, `validate_layout`)
- `export/godot.py` (`export_godot`)
- `schemas/*.json`

```text
MIT License

Copyright (c) 2026 0x0funky

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
```

### 6. `arjun988/blender-skills` (`7b6c2b12b00c9774d4e504f785db32ce9761f250`)

All adapted/rewritten (no verbatim file copies; commercial titles, brands, decals, and wrong `COL_`/`UCX_` claims removed):
- `tools/art3d/budgets.json` (merged from `references/polycount-budgets.md`, `lod-pipeline/references/lod-budgets.md`, `asset-optimization/references/lod-strategies.md`).
- `packs/art-3d/skills/game-art-3d/references/modeling.md` (from `blender-modeler`, `hard-surface`, `collision-proxy`, `lod-pipeline`, `godot-export`).
- `packs/art-3d/skills/game-art-3d/references/characters.md` (from `character-artist`, `retopology`, `rigging`, `animation`).
- `packs/art-3d/skills/game-art-3d/references/surfacing.md` (from `texture-workflow`, `uv-workflow`, `realistic-style`; metal values relabelled linear).
- `packs/art-3d/skills/game-art-3d/references/look-and-style.md` (from style skills, `reference-image-match.md`, `visual-match-checklist.md`, `reference-analysis-template.md`).
- `packs/art-3d/skills/game-art-3d/SKILL.md` (condensed from the above).

```text
MIT License

Copyright (c) 2026 blender-skills contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
```

### 7. `rehan-remade/universal-modder` (`a34eae75732d7fd5e7810abde188063e72829525`)

All adapted/rewritten (no bundled fonts copied; RE/decompilation excluded):
- `tools/art_local/comfy.py` (from `um/comfy.py`: loopback-only, paid nodes refused, checkpoint SHA-256 and licence tracking).
- `tools/art_local/video.py` (from `um/video.py`: local files only, `fps=1/N:round=up` timing fix, edit-list compile).
- `packs/art-local/skills/game-art-local/SKILL.md`, `references/comfy-local.md`, `references/video-assembly.md` (rewritten from the above and `skills/showcase-video/SKILL.md`).
- Idea only: `tools/art2d/sheet/team.py` (`team_mask` concept).

```text
MIT License

Copyright (c) 2026 Rehan and universal-modder contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE
OR OTHER DEALINGS IN THE SOFTWARE.
```

## Tutorial Credits

The tips in `tools/materials/recipe_pool/tips.json` (rendered in `references/tips.md`) paraphrase techniques learned from these videos, in our own words. No video, image, transcript, or material graph from them is included. Thank you to their creators:

- **askNK:** [Material Maker 1.5 - Free & Powerful OpenSource Material Creator!](https://youtu.be/cgUYKD8b_YI)
- **CMZW:** [Material Maker: Matrix Rain Tutorial](https://youtu.be/Pc8criGh82E)
- **Kasper Frandsen:** [Material Maker - Quickie - Stylized Bricks in 21 Nodes](https://youtu.be/9n2nmr9nAv4), [Material Maker - Quickie - Stylized Planks with 22 Nodes](https://youtu.be/4NOsCRhziv8), [Material Maker Quickie - Red Rocks with 15 Nodes](https://youtu.be/A1SDInXAESM), [Using Fill Nodes in Material Maker](https://youtu.be/xJUnNCz-2kk), [Using Transform Nodes in Material Maker](https://youtu.be/pbeB0YHxZQQ)
- **Minipoly:** [Create Wood Patterns Using Math Nodes in Material Maker - Procedural Shapes (Part 5)](https://youtu.be/iWqSVnnWdec), [Material Maker - Create Infinite Cool Patterns Using Math Nodes - Procedural Shapes](https://youtu.be/vV6JIdqLMPg), [Pattern_003 - Beginner Tutorial - Material Maker](https://youtu.be/wmH_eiRHDK0), [Pattern_005 - Beginner Tutorial - Material Maker](https://youtu.be/NRdNCc_9Wv4), [Pattern_011 ( Tiger Stripes ) - Material Maker](https://youtu.be/tSEJpb-iNUo), [Pattern_023 - Material Maker](https://youtu.be/a5gtk0X87dA), [Turn ANY Texture Into Pixel Art! - Material Maker Custom Node](https://youtu.be/DnH9Z6Z8Cg4)
- **Overlord Academy:** [Your textures are fake because of this #texturing](https://youtu.be/X1s5e0wKR00)
- **Pavel Oliva Art:** [Create your first material in Material Maker](https://youtu.be/yKQRfrxJRLM)
- **PIX Cores:** [Add Details With Fill Node In Material Maker](https://youtu.be/Ak15gbbmchk)
- **Quick Guides:** [How to Make a Plastic Material in Blender (Glossy or Matte)](https://youtu.be/Q8nA7HuMWww)
- **StayAtHomeDev:** [Make Professional Greybox Textures - Material Maker Tutorial](https://youtu.be/lqmlKkPJ6Xc)
- **Wojtek Pe:** [Material Maker: Forest Ground - Material Breakdown - Part 2](https://youtu.be/94ESv0i5J04)
