# Local ComfyUI

## What the client allows

- **This machine only.** `http://` with `127.0.0.1`, `localhost` or `[::1]`. Anything else is refused, including
  redirects, and proxy settings are ignored. Set another port with `--url` or `COMFYUI_URL`.
- **Free nodes only.** It asks the server about every node. Paid API nodes, nodes with a key or token input, and
  nodes the server does not know are refused before anything is queued.
- **Limit:** a third-party custom node can call a paid service without saying so. Read the source of any custom
  node pack before trusting it, and keep provider keys off this machine's ComfyUI.

## models.json

Keys are the names exactly as the workflow uses them. Every checkpoint, LoRA, VAE, upscaler or ControlNet file
in the workflow needs an entry.

```json
{
  "base.safetensors": {
    "path": "/data/models/checkpoints/base.safetensors",
    "license": "openrail++",
    "commercial_use": "yes"
  },
  "styles/ink.safetensors": {
    "path": "/data/models/loras/styles/ink.safetensors",
    "license": "author page, no terms given",
    "commercial_use": "unknown"
  }
}
```

- `commercial_use` is `yes`, `no` or `unknown`. The strictest entry decides for the image.
- Take the licence from the model's own page, not from a repost, and never guess `yes`.
- The file holds local paths. Keep it out of git. The manifest stores only name, hash, licence and use.

## Manifest

Each run adds one line to `<out>/comfy_manifest.jsonl`: time, job, output names and hashes, cost 0, model
records, overall `commercial_use`, prompt, seed and the full workflow. Commit it with the images, so anyone can
trace or rebuild one.

## Workflows

- `image` runs the standard text-to-image graph: SD 1.5 checkpoints at `--size 512x512`, SDXL at 1024x1024.
- For anything else, build it in ComfyUI, save it with **Export (API)**, and use `run`.
- `--set NODE.INPUT=text` or `--set NODE.INPUT:=json` changes an input. NODE is an id or a unique title.
- The workflow needs a Save node. Previews are temporary files and are ignored.
- On timeout or Ctrl-C the client removes its own job and interrupts it if it is running. Other people's jobs
  keep going.

## Prompts for game art

Name the subject, view, material, light and background, for example "round iron shield, front view, dented rim,
soft top light, plain grey background". Fix the seed while you change words. Describe looks by traits, not by
game, studio or living-artist names. Models draw poor tiles and grids: make those with the 2D art tools.

## Errors

| Error | Meaning |
| --- | --- |
| `RemoteHostError` | the address is not local |
| `ServerError` | ComfyUI is not running or failed |
| `PaidNodeError` | a node is paid, wants a credential or is unknown |
| `ModelRecordError` | missing checkpoint, licence, use or file |
| `WorkflowError` | bad workflow or override, failed node, or nothing saved |
| `OutputExistsError` | pick another `--name` |
| `JobTimeoutError` | cancelled; raise `--timeout` for slow models |
