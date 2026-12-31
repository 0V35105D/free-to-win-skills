---
name: game-paid-media
description: Quote paid game art, video, 3D, and quota-backed generators offline, then hand the user one submit command. Never spends. Class 1; invoke only as /game-paid-media.
disable-model-invocation: true
metadata: { class: 1 }
---

# Paid media (Class 1)

You prepare a priced quote. The user decides whether to pay, in their own terminal. You never spend money or vendor
quota, and you never handle an API key.

## Before you quote

1. **Try Class 0 first.** Procedural 2D art, headless Blender, and local ComfyUI cost nothing. If one of them can make
   the asset, say so and stop here.
2. **Settle the asset.** You need its purpose, its size or face budget, and what it must match. Ask for whatever is
   missing; a vague prompt buys a wasted take.
3. **Check references.** Send only images the project owns or may use. Keep real people, brands, and other games'
   characters out of prompts and references.

## Quote

`quote` is offline and free, and it is the only `class1.py` command you may run:

```bash
python3 tools/media_router/class1.py quote \
  --provider openai --operation text-to-image --model gpt-image-2.5-flare-2026-09-08 \
  --param quality=medium --param size=1024x1024 \
  --prompt "Brass skeleton key, three-quarter view, flat neutral background"
```

- Name one provider and one exact model. `auto` and `latest` are refused.
- 3D is mesh first. Quote the mesh, let the user inspect it, and only then quote `retexture` for that mesh.
- Start with `--takes 1`. Each take is a separate paid request.
- If the quote is refused, report the reason. Never edit `prices.py`, the ledger, or a quote file to get past it.

Providers, models, and parameters: [providers-and-meshy.md](references/providers-and-meshy.md).

## Hand over

Give the user these five things, then stop:

1. The worst-case cost exactly as printed (dollars, or calls for a quota CLI).
2. Provider, model, operation, and number of takes.
3. The full prompt and every reference file.
4. When the quote expires.
5. The command: `python3 tools/media_router/class1.py submit <quote_id>`

The user runs it in a terminal outside this session. Do not run `submit` yourself in any form, do not ask for a key,
and do not offer to work around a refusal. Terminal setup and refusals:
[quote-workflow.md](references/quote-workflow.md).

## After the user submits

- Assets land in `media_out/<quote_id>/`. Look at them and say what you see before you call one usable.
- Clean-up is Class 0: hand images to the 2D pipeline and GLB files to headless Blender.
- If the result is `ambiguous`, it may have been billed. Do not quote a replacement until the user has checked the
  provider's dashboard.
- In `docs/ai-assets.md`, fill in `Used in` and `Human edits`. The other columns are generated:
  [disclosure-ledger.md](references/disclosure-ledger.md).
