# Providers and Meshy

Prices live only in `tools/media_router/prices.py`, which records its date and sources. A quote always prints the
current worst case, so do not repeat prices from memory.

| Provider | Operation | Model | Parameters (default first) |
| --- | --- | --- | --- |
| `openai` | `text-to-image` | `gpt-image-2.5-flare-2026-09-08`, `gpt-image-2.5-sunburst-2026-09-08` | `quality` medium, low, high, xhigh, max; `size` 1024x1024, 1536x1024, 1024x1536; `background` opaque, transparent |
| `fal` | `image-to-video` | `fal-ai/kling-video/v2.6/pro/image-to-video` | `duration` 5, 10; `generate_audio` false, true; one `--reference` |
| `meshy` | `text-to-3d`, `image-to-3d` | `meshy-7.5` | none; `image-to-3d` takes one `--reference` and no prompt |
| `meshy` | `text-to-3d`, `image-to-3d` | `meshy-t2.5` | `target_polycount` 15000, or 100 to 30000 |
| `meshy` | `retexture` | `meshy-7` | `texture_resolution` 2k, 4k, 8k; `enable_pbr` true, false; needs `--mesh` |
| `codex` | `text-to-image` | `gpt-6.2-sol` | none; counted in calls against the user's subscription |
| `suno`, `elevenlabs` | none yet | none | always refused: no price has been confirmed |

The only tier is `standard`. References are PNG, JPEG, or WebP files inside the project, up to 20 MB. Image editing from
a reference is not available.

## Meshy: mesh first

A texture on a bad mesh is wasted money, so the router never buys both at once.

1. Quote `text-to-3d` or `image-to-3d`. The request always asks for an untextured mesh.
2. After the user submits, inspect the GLB in headless Blender: silhouette, scale, face count, holes.
3. If the mesh is wrong, fix the prompt or reference and quote another mesh. Do not texture it.
4. If it is right, quote `retexture` with `--mesh <task ID or file SHA-256>`. The ledger must show that mesh as finished.

Pick `meshy-t2.5` for game props and characters with a face budget, and `meshy-7.5` for detailed hero assets that will
be retopologised. The router uses Meshy API v2 only.

## Quota CLIs

`codex` spends subscription quota, not dollars, so its cap counts calls. The router removes API keys from its
environment. If the user signed in to `codex` with an API key instead of a subscription, the call is billed in dollars
that this ledger cannot see; ask them to check with `codex login status` first.

**Isolation limit:** API-key providers (`openai`, `fal`, `meshy`) are protected by keeping keys out of agent
environments. `codex` uses a stored local CLI login outside environment variables, so credential isolation only holds for
`codex` if the agent does not share a logged-in home directory with it. `submit` also refuses when `CLAUDECODE` is set,
but that check is mitigation only, not a hard security boundary.
