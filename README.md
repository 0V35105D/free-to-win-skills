# Free to Win Skills

**Open-source game development skills for Claude Code.** Make games in Godot 4.8 or the browser, with free tools that run on your own computer. By default, the guards block your agent from calling paid services.

Not pay to win. Free to win.

## What you get

| Skills | What they help with |
| --- | --- |
| `game-setup-project` | Sets up your project: what you want to make, with which software, and what the agent may spend |
| `game-genres`, `game-craft`, `game-balance` | 69 genre sheets, core loop, levels, difficulty, and balance math |
| `game-feel`, `game-audio`, `game-playtest` | Controls and juice, sound, and playtest sessions with real players |
| `game-godot`, `game-verify` | Godot 4.8 and typed GDScript, plus screenshots and checks that prove a change works |
| `game-web-proto` | Quick prototypes in TypeScript, with canvas or Three.js |
| `game-art-2d` | Pixel art, animation, sprite sheets, autotiles, and maps |
| `game-art-3d`, `game-materials` | Headless Blender models, and procedural materials with ready-made recipes |
| `game-art-local` | Images from your own ComfyUI, and trailers cut with ffmpeg |

## Start a game

You need [Claude Code](https://code.claude.com/docs), Python 3.10 or newer, and Git. It is developed and tested on Linux; macOS and Windows are untested.

1. Get the skills and put the setup skill in your game's folder:

   ```bash
   git clone https://github.com/0V35105D/free-to-win-skills.git
   cd free-to-win-skills
   python3 scripts/install.py install --profile meta-only --target ../my-game
   ```

2. Open Claude Code in that folder:

   ```bash
   cd ../my-game && claude
   ```

3. Run `/game-setup-project`. It asks what you want to make, installs the right profile, and lets you set the guards.

The files are copied into your game's folder, so you can commit them and they also work in cloud sessions.

### Profiles

The setup skill picks one for you. Install only the software your profile needs.

| Profile | For | Software |
| --- | --- | --- |
| `godot-core` | Godot games with your own art tools | Godot 4.8 |
| `godot-2d` | 2D Godot games | Godot 4.8, [uv](https://docs.astral.sh/uv/) |
| `godot-3d` | 3D Godot games | Godot 4.8, Blender 5.3, Material Maker 1.8 |
| `web-proto` | Browser prototypes | Node.js; Material Maker 1.8 for materials |
| `assets-class0` | Free art tools only | uv, Blender 5.3, Material Maker 1.8, ffmpeg, ComfyUI |
| `full` | Everything | All of the above |
| `meta-only` | Setup skill, shared rules, and guards | None |

## Guards

The guards stop an agent from spending your money by accident. Each setting is `block`, `ask`, or `allow`:

| Setting | Covers | Default |
| --- | --- | --- |
| `paid_apis` | Paid image, video, audio, 3D, and LLM services | `block` |
| `domains_hosting` | Domain registrars, cloud hosting, and payment services | `block` |
| `agent_clis` | Other coding agents that use up a subscription | `ask` |
| `other_mcp` | Every other MCP tool | `allow` |

Run `/game-setup-project` again to change them or to make an exception for one service. Your choices are saved in `.claude/hooks/guard_config.json`.

**Know the limit:** the guard reads commands and tool names. It cannot see what a script does once it runs, so keep paid API keys out of your agent's environment.

## Better with Reticle

[Reticle](https://github.com/0V35105D/reticle) covers planning, building, testing, and debugging. Free to Win covers the game. Neither needs the other, and their skills are written not to overlap.

```text
/plugin marketplace add 0V35105D/reticle
/plugin install reticle-workflow@reticle
```

## Work on the skills

```bash
python3 scripts/install.py --list-profiles
python3 -m unittest discover -s evals -p 'test_*.py' -v
```

The full test run needs Godot, Blender, Material Maker, ffmpeg, Node.js, and a display.

| Read | For |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Rules for changing this repository |
| [CONTEXT.md](CONTEXT.md) | What the terms mean |
| [Architecture](docs/architecture.md) | How the packs, tools, and guards fit together |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Running the tests and sending changes |

## Credits and licence

[MIT](LICENSE). Parts are adapted from other MIT projects, and many material tips come from generous tutorial makers. [THIRD-PARTY.md](THIRD-PARTY.md) thanks them all.

---

## 💸 Paid DLC

*Optional. Not required to finish the game. Not sold by us, and we don't get a cut.*

Every skill above works without this section. If you still want to open your wallet, the `game-paid-media` skill can price these for you:

| DLC pack | Contents | Price |
| --- | --- | --- |
| 🎨 **The Skin Pack** | Images from OpenAI | Your OpenAI bill |
| 🎬 **The Cutscene Pack** | Kling video through fal | Your fal bill |
| 🗿 **The Loot Mesh Pack** | 3D models and textures from Meshy | Your Meshy bill |
| 🎟️ **The Season Pass** | Images through Codex | Your existing subscription's quota |
| 🎵 **The Soundtrack** | Suno and ElevenLabs | Not available: no confirmed price, so the tool refuses |

**No surprise microtransactions:**

1. The agent makes a free, offline quote with the worst-case cost.
2. You set a spending cap and run the one `submit` command in your own terminal. The agent is blocked from running it.
3. Every purchase goes into a ledger in your project, so you know what you spent.

To unlock it, install the `full` profile, or `assets-class1` for this pack alone, and run `/game-paid-media`.

No loot boxes were harmed in the making of this README.
