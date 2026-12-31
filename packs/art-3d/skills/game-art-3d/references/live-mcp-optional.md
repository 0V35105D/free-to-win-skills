# Optional: drive an open Blender window

The headless tools are the supported path. A live connection only helps when the user wants to watch and steer
in the Blender window. It is their choice to install, on their own Linux desktop, outside this repository.

Tool: `mcp-for-blender`, pinned to `2.7.0` (facts below from its package page, 2026-12-26; not run here).

## Rules

- **Licence:** GPL-3.0-or-later since 2.4.0. Never copy its add-on, server code or prompts into this repository
  or a game project, and never commit an `.mcp.json` for it. Using it does not change the licence of your art.
- **No Class-1 calls:** it can also start paid work: model generators, image and video generation, cloud
  rendering and hosted "premium" credits. Leave every one switched off, store no provider keys in its
  preferences or environment, and do not call `generate_3d`, `generate_image`, `generate_video`,
  `generate_gaussian_world` or `render_cloud`. `rig_model` can also use a paid service. Asking for a paid asset
  goes through the Class-1 quote flow.
- **It runs Python in Blender.** The local socket has no password. Keep it on `localhost` and never enable
  remote connections.
- **Safe mode is a filter, not a sandbox.** It checks scripts before they run and blocks obvious file, network
  and process access. Work on a copy of the `.blend` and save first anyway.
- Downloaded library models have their own licences. Record each one.

## Setup the user runs

```bash
claude mcp add blender --scope local \
  --env BLENDER_MCP_SAFE_MODE=1 --env DISABLE_TELEMETRY=true \
  -- uvx mcp-for-blender==2.7.0
uvx mcp-for-blender==2.7.0 install-addon
```

Local scope keeps the entry out of the project. If the user set `other_mcp` to `block` in the guard settings, they
have to allow this server themselves with `/game-setup-project`.

## Afterwards

Save the `.blend`, then run `validate`, `render` and `export` from the skill as usual. A viewport screenshot
does not replace them.
