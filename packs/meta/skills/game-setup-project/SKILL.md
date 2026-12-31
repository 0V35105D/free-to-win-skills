---
name: game-setup-project
description: Set up a game project - ask what to make and with which software, install the matching profile, and choose which paid services are blocked. Use for a new project or to change the guards.
---

# Set up a project

Ask, show the result, then write. Ask with AskUserQuestion where it is available, one round at a time. Skip anything
the user has already told you. If they only want to change the guards, go straight to step 3.

## 1. Look first

- Read `.ftw-lock.json` (installed profile), `.claude/hooks/guard_config.json` (guard choices, if any), and
  `AGENTS.md`. Use the Read tool: the guard asks for approval when a shell command that runs programs names the guard
  file. Look for `project.godot` or `package.json`.
- Check what is installed: `godot --version`, `blender --version`, `node --version`, `ffmpeg -version`. Report what is
  missing. Install nothing without a yes.

## 2. The game and the software

First ask only what they want to make: a sentence or two on the game, 2D or 3D, and where it should be played. Wait for
the answer. Then, in a new round, ask which software they want to use, and suggest the row that fits their answer.

| They want | Profile |
| --- | --- |
| Godot, 2D | `godot-2d` |
| Godot, 3D (Blender, Material Maker) | `godot-3d` |
| Godot, own art tools | `godot-core` |
| Browser game or quick prototype | `web-proto` |
| Art tools only | `assets-class0` |
| 2D and 3D together, local ComfyUI, or priced quotes for paid art | `full` |

Unity, Unreal, GameMaker and other engines have no pack. Say so plainly: offer `meta-only`, which still gives them the
guards, or a supported engine.

## 3. The guards

Explain in one line: the guards stop an agent from spending the user's money by accident. Show this table and ask
whether to keep the defaults or change them:

| Setting | Covers | Default |
| --- | --- | --- |
| `paid_apis` | Paid image, video, audio, 3D and LLM services, such as fal, Meshy, Suno and OpenAI | `block` |
| `domains_hosting` | Domain registrars, cloud hosting and payments, such as GoDaddy, Cloudflare, Vercel, AWS and Stripe | `block` |
| `agent_clis` | Other coding agents that use a subscription, such as Codex, Gemini and Claude | `ask` |
| `other_mcp` | Every other MCP tool | `allow` |

- `block` refuses, `ask` prompts the user each time, `allow` leaves it to Claude Code's normal permissions.
- Ask which paid services they already use or want kept off. Put those in `overrides`, which beat the category. A key is
  a host (`api.example.com`), a command (`vercel`) or an MCP server (`mcp__suno`). A service often needs all three.
- Before you set anything paid to `allow`, say that the agent could then spend money without asking, and suggest `ask`.
  Never loosen a setting the user did not name.
- `class1.py submit` stays blocked whatever they choose. Only the user runs it, in their own terminal.

## 4. Confirm, then write

Show the game summary, software, profile and guard choices together. After a yes:

1. **Profile**, if it changes. Look for the `free-to-win-skills` folder they cloned, starting with
   `../free-to-win-skills`; ask where it is only if it is not there. Then run
   `python3 <free-to-win-skills>/scripts/install.py install --profile <profile> --target .`. If it reports a local edit
   or an existing file, show the user. Do not add `--force` yourself.
2. **Guards.** Write `.claude/hooks/guard_config.json` with the Write tool. Claude Code asks the user to approve it.

   ```json
   {
     "paid_apis": "block",
     "domains_hosting": "block",
     "agent_clis": "ask",
     "other_mcp": "allow",
     "overrides": { "vercel": "ask", "api.vercel.com": "ask", "mcp__vercel": "ask" }
   }
   ```

3. **Game.** Fill in the `This game` section of `AGENTS.md` with the summary and software. If there is no `AGENTS.md`,
   create it, plus a `CLAUDE.md` holding only `@AGENTS.md`. Keep what is already there.

## 5. Check and hand over

- `python3 -B .claude/hooks/class1_guard.py --show` must exit 0 and print the choices they made. An invalid file blocks
  every category until it is fixed.
- `python3 <free-to-win-skills>/scripts/install.py check --target .` must print `OK`.
- Tell them to restart Claude Code if the profile changed, so new skills and hooks load.
- Be honest about the limit: the guard reads commands and tool names. It cannot see what a script does once it runs, so
  paid API keys should stay out of the agent's environment.
- Suggest one next step: Reticle's `discover` skill if it is installed, otherwise `game-genres` or `game-craft`.
