#!/usr/bin/env python3
"""End-to-end profile installation and CLI dogfood tests (stdlib-only, offline)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from evals import test_bundle as bundle_eval

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SCRIPT = REPO_ROOT / "scripts" / "install.py"
OPENAI_MODEL = "gpt-image-2.5-flare-2026-09-08"

CRAFT_SKILLS = frozenset(
    {
        "game-genres",
        "game-craft",
        "game-balance",
        "game-playtest",
        "game-feel",
        "game-audio",
    }
)
ALL_SKILLS = (
    CRAFT_SKILLS
    | {
        "game-verify",
        "game-godot",
        "game-web-proto",
        "game-art-2d",
        "game-art-3d",
        "game-materials",
        "game-art-local",
        "game-paid-media",
    }
)
ALL_TOOLS = frozenset({"design_math", "web_proto", "art2d", "art3d", "materials", "art_local", "media_router"})


def run_cmd(
    argv: list[str],
    *,
    cwd: Path | None = None,
    stdin_text: str | None = None,
    timeout: int = 30,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        cwd=str(cwd) if cwd is not None else None,
        input=stdin_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def install_profile(profile: str, target: Path) -> None:
    proc = run_cmd([sys.executable, "-B", str(INSTALL_SCRIPT), "install", "--profile", profile, "--target", str(target)])
    if proc.returncode != 0:
        raise AssertionError(f"install {profile} failed ({proc.returncode}): stdout={proc.stdout} stderr={proc.stderr}")


def check_profile(target: Path) -> subprocess.CompletedProcess[str]:
    return run_cmd([sys.executable, "-B", str(INSTALL_SCRIPT), "check", "--target", str(target)])


def installed_skills(target: Path) -> set[str]:
    sd = target / ".claude" / "skills"
    return {p.name for p in sd.iterdir() if p.is_dir()} if sd.is_dir() else set()


def installed_tools(target: Path) -> set[str]:
    td = target / "tools"
    return {p.name for p in td.iterdir() if p.is_dir()} if td.is_dir() else set()


class TestInstallDogfood(unittest.TestCase):
    def test_profile_matrix_install_check_and_bundle_hygiene(self) -> None:
        matrix: list[tuple[str, set[str], set[str], bool]] = [
            ("godot-2d", set(CRAFT_SKILLS) | {"game-verify", "game-godot", "game-art-2d"}, {"design_math", "art2d"}, True),
            ("godot-3d", set(CRAFT_SKILLS) | {"game-verify", "game-godot", "game-art-3d", "game-materials"}, {"design_math", "art3d", "materials"}, True),
            ("web-proto", set(CRAFT_SKILLS) | {"game-web-proto", "game-materials"}, {"design_math", "web_proto", "materials"}, False),
            ("assets-class0", {"game-art-2d", "game-art-3d", "game-materials", "game-art-local"}, {"art2d", "art3d", "materials", "art_local"}, False),
            ("assets-class1", {"game-paid-media"}, {"media_router"}, False),
            ("full", set(ALL_SKILLS), set(ALL_TOOLS), True),
        ]
        for profile, expected_skills, expected_tools, expect_kit in matrix:
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "game"
                install_profile(profile, target)

                chk = check_profile(target)
                self.assertEqual(chk.returncode, 0, f"check failed: {chk.stdout}\n{chk.stderr}")

                errs = bundle_eval.validate_claude_dir(target / ".claude")
                self.assertEqual(errs, [], f"{profile} .claude/ failed validation: {errs}")

                self.assertEqual(installed_skills(target), expected_skills | {"game-setup-project"})
                self.assertEqual(installed_tools(target), expected_tools)
                self.assertEqual((target / "scripts" / "check.sh").is_file(), expect_kit)
                self.assertEqual((target / "game" / "debug" / "boot.gd").is_file(), expect_kit)
                self.assertEqual((target / "AGENTS.md").is_file(), expect_kit)
                self.assertEqual((target / "CLAUDE.md").is_file(), expect_kit)
                if expect_kit:
                    self.assertEqual((target / "CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")

                notice_path = target / ".claude" / "THIRD-PARTY.md"
                self.assertTrue(notice_path.is_file(), f"{profile}: missing .claude/THIRD-PARTY.md")
                notice_text = notice_path.read_text(encoding="utf-8")
                self.assertIn("Permission is hereby granted", notice_text)
                for holder in (
                    "EL4CTEO",
                    "Donchitos",
                    "Arcos Labs",
                    "three.js authors",
                    "0x0funky",
                    "blender-skills contributors",
                    "universal-modder contributors",
                ):
                    self.assertIn(holder, notice_text, f"{profile}: missing notice holder {holder}")

                settings = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
                session_cmds = [
                    h.get("command", "")
                    for entry in settings.get("hooks", {}).get("SessionStart", [])
                    for h in entry.get("hooks", [])
                ]
                has_godot_hook = any("install-godot.sh" in c for c in session_cmds)
                self.assertEqual(has_godot_hook, expect_kit, f"{profile}: unexpected SessionStart hooks {session_cmds}")

                rules = {p.name for p in (target / ".claude" / "rules").glob("*.md")}
                self.assertEqual(rules, {"godot-scenes.md", "gdscript.md", "web-proto.md", "process-fallback.md"})
                self.assertTrue((target / ".claude" / "agents" / "visual-judge.md").is_file())
                self.assertTrue((target / ".claude" / "hooks" / "class1_guard.py").is_file())

    def test_installed_full_tools_and_guard_run_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            install_profile("full", target)

            guard = target / ".claude" / "hooks" / "class1_guard.py"
            blocked = run_cmd(
                [sys.executable, "-B", str(guard)],
                stdin_text=json.dumps(
                    {"tool_name": "Bash", "tool_input": {"command": "python3 tools/media_router/class1.py submit q1"}}
                ),
            )
            self.assertEqual(blocked.returncode, 2, blocked.stderr)

            allowed = run_cmd(
                [sys.executable, "-B", str(guard)],
                stdin_text=json.dumps(
                    {"tool_name": "Bash", "tool_input": {"command": "python3 tools/media_router/class1.py quote --help"}}
                ),
            )
            self.assertEqual(allowed.returncode, 0, allowed.stderr)

            quote = run_cmd(
                [
                    sys.executable,
                    "-B",
                    "tools/media_router/class1.py",
                    "quote",
                    "--root",
                    str(target),
                    "--provider",
                    "openai",
                    "--operation",
                    "text-to-image",
                    "--model",
                    OPENAI_MODEL,
                    "--prompt",
                    "a brass key",
                ],
                cwd=target,
            )
            self.assertEqual(quote.returncode, 0, f"stdout={quote.stdout}\nstderr={quote.stderr}")
            quote_data = json.loads(quote.stdout)
            quote_file = target / "media_quotes" / f"{quote_data['quote_id']}.json"
            self.assertTrue(quote_file.is_file(), f"missing quote file: {quote_file}")

            genre = run_cmd(
                [sys.executable, "-B", ".claude/skills/game-genres/scripts/find.py", "--query", "platformer"],
                cwd=target,
            )
            self.assertEqual(genre.returncode, 0, genre.stderr)
            self.assertIn("platformer", genre.stdout.lower())

            for rel_cli in (
                "tools/design_math/balance.py",
                "tools/art2d/cli.py",
                "tools/art3d/run_art3d.py",
                "tools/materials/materials.py",
                "tools/art_local/comfy.py",
                "tools/art_local/video.py",
                "tools/web_proto/scaffold.py",
            ):
                with self.subTest(cli=rel_cli):
                    proc = run_cmd([sys.executable, "-B", rel_cli, "--help"], cwd=target)
                    self.assertEqual(proc.returncode, 0, f"{rel_cli}: {proc.stderr}")

            # Tampering with installed guard must fail lockfile check.
            guard.write_text(guard.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
            tampered = check_profile(target)
            self.assertEqual(tampered.returncode, 1, f"expected check failure: {tampered.stdout}\n{tampered.stderr}")
            self.assertIn(".claude/hooks/class1_guard.py", tampered.stdout + tampered.stderr)

    def test_installed_godot_3d_materials_override_and_suite_write_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            install_profile("godot-3d", target)
            cli = [sys.executable, "-B", "tools/materials/materials.py"]
            proc = run_cmd([
                *cli, "recipe", "instantiate", "vein_cut_stone_floor", "floor.ptex",
                "--set", "tiles.rows=12", "--json",
            ], cwd=target)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["validation"]["verdict"], "SHIP")
            graph = json.loads((target / "floor.ptex").read_text())
            tiles = next(node for node in graph["nodes"] if node["name"] == "tiles")
            self.assertEqual(tiles["parameters"]["rows"], 12)
            check = run_cmd([*cli, "graph", "validate", "floor.ptex", "--json"], cwd=target)
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertEqual(json.loads(check.stdout)["errors"], [])

            self.assertFalse((target / "packs").exists())
            tip = ["tips", "add", "local-tip", "--category", "CLI", "--text", "Use local graphs."]
            local = run_cmd([*cli, *tip, "--pool", "project"], cwd=target)
            self.assertEqual(local.returncode, 0, local.stderr)
            for args in (
                [*tip, "--suite"],
                ["tips", "promote", "local-tip", "--from-pool", "project"],
                ["ingest", "sync-docs"],
            ):
                with self.subTest(command=args):
                    refused = run_cmd([*cli, *args], cwd=target)
                    self.assertNotEqual(refused.returncode, 0)
                    self.assertIn("Refusing Suite Pool write", refused.stderr)
                    self.assertFalse((target / "packs").exists())
            self.assertEqual(check_profile(target).returncode, 0)

    def test_installed_godot_2d_check_sh_runs_against_godot_48(self) -> None:
        if shutil.which("godot") is None:
            self.skipTest("godot binary not on PATH")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game-repo"
            install_profile("godot-2d", target)

            game_dir = target / "game"
            (game_dir / "project.godot").write_text(
                'config_version=5\n'
                '[application]\n'
                'config/name="dogfood"\n'
                'run/main_scene="res://main.tscn"\n'
                '[autoload]\n'
                'Score="*res://score.gd"\n'
                '[debug]\n'
                'gdscript/warnings/untyped_declaration=2\n',
                encoding="utf-8",
            )
            (game_dir / "score.gd").write_text(
                "extends Node\nvar ticks: int = 0\nfunc _physics_process(_delta: float) -> void:\n\tticks += 1\n",
                encoding="utf-8",
            )
            (game_dir / "main.tscn").write_text(
                '[gd_scene format=3]\n[node name="Main" type="Node2D"]\n',
                encoding="utf-8",
            )
            (game_dir / "tests" / "test_smoke.gd").write_text(
                "extends RefCounted\n"
                "func _init(_tree: SceneTree) -> void:\n"
                "\tpass\n"
                "func test_autoload_ready() -> bool:\n"
                "\treturn Score.is_node_ready()\n",
                encoding="utf-8",
            )

            chk = run_cmd(["bash", "scripts/check.sh"], cwd=target, timeout=60)
            self.assertEqual(chk.returncode, 0, f"check.sh failed:\nstdout={chk.stdout}\nstderr={chk.stderr}")

            # Reinstall twice and ensure SessionStart install-godot.sh stays deduplicated.
            install_profile("godot-2d", target)
            install_profile("godot-2d", target)
            settings = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
            session_cmds = [
                h.get("command", "")
                for entry in settings.get("hooks", {}).get("SessionStart", [])
                for h in entry.get("hooks", [])
            ]
            self.assertEqual(sum(1 for c in session_cmds if "install-godot.sh" in c), 1, session_cmds)


if __name__ == "__main__":
    unittest.main()
