#!/usr/bin/env python3
"""Tests for scripts/install.py profile composer and lockfile verifier (stdlib-only)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from evals import test_bundle as bundle_eval

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SCRIPT = REPO_ROOT / "scripts" / "install.py"


def run_installer(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(INSTALL_SCRIPT), *args],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


class TestInstaller(unittest.TestCase):
    def test_list_profiles_reports_ready_and_missing(self) -> None:
        proc = run_installer("--list-profiles")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for profile in (
            "meta-only",
            "godot-core",
            "godot-2d",
            "godot-3d",
            "web-proto",
            "assets-class0",
            "assets-class1",
            "full",
        ):
            self.assertRegex(proc.stdout, rf"(?m)^{profile}\s+\[ready\]")
        self.assertNotIn("missing packs", proc.stdout)

    def test_install_meta_only_and_check_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            proc = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout} stderr={proc.stderr}")

            expected = [
                ".claude/rules/godot-scenes.md",
                ".claude/rules/gdscript.md",
                ".claude/rules/web-proto.md",
                ".claude/rules/process-fallback.md",
                ".claude/agents/visual-judge.md",
                ".claude/hooks/class1_guard.py",
                ".claude/skills/game-setup-project/SKILL.md",
                ".claude/settings.json",
                ".ftw-lock.json",
            ]
            for rel in expected:
                self.assertTrue((target / rel).exists(), f"Missing installed file: {rel}")

            lock = json.loads((target / ".ftw-lock.json").read_text(encoding="utf-8"))
            self.assertEqual(lock["schema_version"], 1)
            self.assertEqual(lock["profile"], "meta-only")
            self.assertIn(".claude/hooks/class1_guard.py", lock["files"])
            self.assertNotEqual(lock.get("suite_commit", ""), "")

            errors = bundle_eval.validate_claude_dir(target / ".claude")
            self.assertEqual(errors, [], f"Installed .claude/ failed validation: {errors}")

            guard = target / ".claude" / "hooks" / "class1_guard.py"
            blocked = subprocess.run(
                [sys.executable, "-B", str(guard)],
                input=json.dumps(
                    {"tool_name": "Bash", "tool_input": {"command": "python3 tools/media_router/class1.py submit x"}}
                ),
                text=True,
                capture_output=True,
                timeout=5,
                check=False,
            )
            self.assertEqual(blocked.returncode, 2)
            allowed = subprocess.run(
                [sys.executable, "-B", str(guard)],
                input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}}),
                text=True,
                capture_output=True,
                timeout=5,
                check=False,
            )
            self.assertEqual(allowed.returncode, 0)

            chk = run_installer("check", "--target", str(target))
            self.assertEqual(chk.returncode, 0, f"stdout={chk.stdout} stderr={chk.stderr}")

    def test_drift_detection_refuses_overwrite_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "meta-only", "--target", str(target)).returncode,
                0,
            )
            rule = target / ".claude" / "rules" / "gdscript.md"
            rule.write_text(rule.read_text(encoding="utf-8") + "\n# local edit\n", encoding="utf-8")

            chk = run_installer("check", "--target", str(target))
            self.assertEqual(chk.returncode, 1)
            self.assertIn(".claude/rules/gdscript.md", chk.stdout + chk.stderr)

            refused = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(refused.returncode, 2)
            self.assertIn("# local edit", rule.read_text(encoding="utf-8"))

            forced = run_installer("install", "--profile", "meta-only", "--target", str(target), "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertNotIn("# local edit", rule.read_text(encoding="utf-8"))
            self.assertEqual(run_installer("check", "--target", str(target)).returncode, 0)

    def test_refuses_unmanaged_existing_file_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            rule = target / ".claude" / "rules" / "gdscript.md"
            rule.parent.mkdir(parents=True)
            rule.write_text("# user file\n", encoding="utf-8")

            refused = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(refused.returncode, 2)
            self.assertEqual(rule.read_text(encoding="utf-8"), "# user file\n")
            self.assertFalse((target / ".ftw-lock.json").exists())

    def test_refuses_symlinks_and_path_type_conflicts_even_with_force(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            target = Path(tmp) / "game"
            target.mkdir()
            (target / ".claude").symlink_to(outside)

            for extra in ([], ["--force"]):
                proc = run_installer("install", "--profile", "meta-only", "--target", str(target), *extra)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(list(outside.iterdir()), [])

        with tempfile.TemporaryDirectory() as tmp:
            outside_file = Path(tmp) / "escaped.md"
            target = Path(tmp) / "game"
            (target / ".claude" / "rules").mkdir(parents=True)
            (target / ".claude" / "rules" / "gdscript.md").symlink_to(outside_file)
            proc = run_installer("install", "--profile", "meta-only", "--target", str(target), "--force")
            self.assertEqual(proc.returncode, 2)
            self.assertFalse(outside_file.exists())

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            (target / ".claude").mkdir(parents=True)
            (target / ".claude" / "hooks").write_text("not a dir", encoding="utf-8")
            proc = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(proc.returncode, 2)
            self.assertFalse((target / ".claude" / "rules").exists())
            self.assertFalse((target / ".ftw-lock.json").exists())

    def test_refuses_disabled_hooks_and_permission_request(self) -> None:
        for bad_settings in ({"disableAllHooks": True}, {"hooks": {"PermissionRequest": []}}):
            with self.subTest(bad_settings=bad_settings), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "game"
                sp = target / ".claude" / "settings.json"
                sp.parent.mkdir(parents=True)
                sp.write_text(json.dumps(bad_settings), encoding="utf-8")
                proc = run_installer("install", "--profile", "meta-only", "--target", str(target))
                self.assertEqual(proc.returncode, 2)
                self.assertFalse((target / ".ftw-lock.json").exists())

    def test_preserves_sibling_hooks_on_reinstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "meta-only", "--target", str(target)).returncode,
                0,
            )
            sp = target / ".claude" / "settings.json"
            data = json.loads(sp.read_text(encoding="utf-8"))
            data["hooks"]["PreToolUse"][0]["hooks"].append({"type": "command", "command": "mine.sh", "timeout": 5})
            sp.write_text(json.dumps(data, indent=2), encoding="utf-8")

            reinstall = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(reinstall.returncode, 0, reinstall.stderr)
            merged = json.loads(sp.read_text(encoding="utf-8"))
            cmds = [h["command"] for h in merged["hooks"]["PreToolUse"][0]["hooks"]]
            self.assertIn("mine.sh", cmds)
            self.assertEqual(sum(1 for c in cmds if "class1_guard.py" in c), 1)
            self.assertEqual(bundle_eval.validate_claude_dir(target / ".claude"), [])

    def test_check_rejects_traversal_and_malformed_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            target.mkdir()
            (target / ".ftw-lock.json").write_text("[]", encoding="utf-8")
            self.assertEqual(run_installer("check", "--target", str(target)).returncode, 1)

            (target / ".ftw-lock.json").write_text(
                json.dumps({"schema_version": 1, "files": {"../escape.txt": "0" * 64, ".": "0" * 64}}),
                encoding="utf-8",
            )
            proc = run_installer("check", "--target", str(target))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("UNSAFE", proc.stderr)

            (target / ".ftw-lock.json").write_bytes(b"\xff\xfe\x00invalid")
            self.assertEqual(run_installer("check", "--target", str(target)).returncode, 1)

    def test_check_enforces_mandatory_guard_and_local_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "meta-only", "--target", str(target)).returncode,
                0,
            )
            # Removing guard & settings from lock and deleting guard must still fail check.
            lock_path = target / ".ftw-lock.json"
            lock = json.loads(lock_path.read_text(encoding="utf-8"))
            lock["files"].pop(".claude/hooks/class1_guard.py")
            lock["files"].pop(".claude/settings.json")
            lock_path.write_text(json.dumps(lock), encoding="utf-8")
            (target / ".claude" / "hooks" / "class1_guard.py").unlink()
            chk = run_installer("check", "--target", str(target))
            self.assertEqual(chk.returncode, 1)
            self.assertIn("MISSING_FROM_LOCK", chk.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "meta-only", "--target", str(target)).returncode,
                0,
            )
            # Emptying permissions.deny (even with updated lock hash) must fail check.
            sp = target / ".claude" / "settings.json"
            data = json.loads(sp.read_text(encoding="utf-8"))
            data["permissions"]["deny"] = []
            raw = (json.dumps(data, indent=2) + "\n").encode("utf-8")
            sp.write_bytes(raw)
            import hashlib

            lock_path = target / ".ftw-lock.json"
            lock = json.loads(lock_path.read_text(encoding="utf-8"))
            lock["files"][".claude/settings.json"] = hashlib.sha256(raw).hexdigest()
            lock_path.write_text(json.dumps(lock), encoding="utf-8")
            chk = run_installer("check", "--target", str(target))
            self.assertEqual(chk.returncode, 1)
            self.assertIn("permissions.deny", chk.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "meta-only", "--target", str(target)).returncode,
                0,
            )
            # PreToolUse: null must fail cleanly (no traceback).
            sp = target / ".claude" / "settings.json"
            data = json.loads(sp.read_text(encoding="utf-8"))
            data["hooks"]["PreToolUse"] = None
            sp.write_text(json.dumps(data), encoding="utf-8")
            chk = run_installer("check", "--target", str(target))
            self.assertEqual(chk.returncode, 1)
            self.assertNotIn("Traceback", chk.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "meta-only", "--target", str(target)).returncode,
                0,
            )
            (target / ".claude" / "settings.local.json").write_text(
                json.dumps({"disableAllHooks": True}), encoding="utf-8"
            )
            chk = run_installer("check", "--target", str(target))
            self.assertEqual(chk.returncode, 1)
            self.assertIn("GUARD_LOCAL", chk.stderr)

    def test_install_target_under_regular_file_and_non_utf8_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "file"
            blocker.write_text("x", encoding="utf-8")
            proc = run_installer("install", "--profile", "meta-only", "--target", str(blocker / "game"))
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn("Traceback", proc.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            sp = target / ".claude" / "settings.json"
            sp.parent.mkdir(parents=True)
            sp.write_bytes(b"\xff\xfe\x00bad")
            proc = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(proc.returncode, 2)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertFalse((target / ".ftw-lock.json").exists())

    def test_unbuilt_profile_fails_closed_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            proc = run_installer("install", "--profile", "nonexistent-profile", "--target", str(target))
            self.assertEqual(proc.returncode, 2)
            self.assertFalse(target.exists())

        import contextlib
        import io
        from scripts import install as installer_mod

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            manifest = tmp_path / "profiles.json"
            manifest.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "packs": {"meta": {"rules": [], "agents": [], "hooks": [], "data": [], "skills": [], "tools": []}},
                        "profiles": {"unbuilt": {"description": "Synthetic unbuilt", "packs": ["meta", "missing-pack"]}},
                    }
                ),
                encoding="utf-8",
            )
            target = tmp_path / "game"
            orig_manifest = installer_mod.MANIFEST_PATH
            try:
                installer_mod.MANIFEST_PATH = manifest
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    list_rc = installer_mod.cmd_list_profiles()
                self.assertEqual(list_rc, 0)
                self.assertIn("missing packs", out.getvalue())

                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc = installer_mod.cmd_install("unbuilt", target, force=False)
                self.assertEqual(rc, 2)
                self.assertIn("missing-pack", err.getvalue())
                self.assertFalse(target.exists())
            finally:
                installer_mod.MANIFEST_PATH = orig_manifest

    def test_merges_existing_settings_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            settings_path = target / ".claude" / "settings.json"
            settings_path.parent.mkdir(parents=True)
            settings_path.write_text(
                json.dumps(
                    {
                        "model": "sonnet",
                        "env": {"CUSTOM_FLAG": "1"},
                        "permissions": {"allow": ["Bash(git status)"]},
                        "deniedMcpServers": [{"serverName": "Custom_Server"}],
                        "skillOverrides": {
                            "custom:skill": "off",
                            "anthropic-skills:google-workspace": "user-set",
                        },
                        "hooks": {
                            "SessionStart": [
                                {"hooks": [{"type": "command", "command": "echo hi", "timeout": 5}]}
                            ]
                        },
                    }
                ),
                encoding="utf-8",
            )

            first = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_installer("install", "--profile", "meta-only", "--target", str(target))
            self.assertEqual(second.returncode, 0, second.stderr)

            merged = json.loads(settings_path.read_text(encoding="utf-8"))
            self.assertEqual(merged["model"], "sonnet")
            self.assertEqual(merged["env"], {"CUSTOM_FLAG": "1"})
            self.assertIn("Bash(git status)", merged["permissions"]["allow"])
            self.assertIn("Bash(*class1.py submit*)", merged["permissions"]["deny"])
            self.assertIn("Edit(/.claude/**)", merged["permissions"]["ask"])
            self.assertEqual(
                merged["deniedMcpServers"],
                [{"serverName": "Custom_Server"}],
            )
            self.assertEqual(
                merged["skillOverrides"],
                {
                    "custom:skill": "off",
                    "anthropic-skills:google-workspace": "user-set",
                },
            )
            self.assertEqual(len(merged["hooks"]["SessionStart"]), 1)
            self.assertEqual(len(merged["hooks"]["PreToolUse"]), 1)
            self.assertEqual(bundle_eval.validate_claude_dir(target / ".claude"), [])

        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "fresh"
            proc = run_installer("install", "--profile", "meta-only", "--target", str(fresh))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            fresh_settings = json.loads((fresh / ".claude" / "settings.json").read_text(encoding="utf-8"))
            # Only spending is denied by default: ordinary connectors stay usable.
            self.assertEqual(set(fresh_settings["permissions"]["deny"]), set(bundle_eval.REQUIRED_DENY_RULES))
            self.assertNotIn("deniedMcpServers", fresh_settings)

            # Reinstalling keeps the user's guard choices.
            config = fresh / ".claude" / "hooks" / "guard_config.json"
            config.write_text('{"agent_clis": "allow"}', encoding="utf-8")
            again = run_installer("install", "--profile", "web-proto", "--target", str(fresh))
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(config.read_text(encoding="utf-8"), '{"agent_clis": "allow"}')
            self.assertEqual(run_installer("check", "--target", str(fresh)).returncode, 0)

    def test_create_once_agents_and_claude_md(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "godot-2d", "--target", str(target)).returncode,
                0,
            )
            agents = target / "AGENTS.md"
            claude = target / "CLAUDE.md"
            self.assertTrue(agents.is_file())
            self.assertEqual(claude.read_text(encoding="utf-8"), "@AGENTS.md\n")

            lock = json.loads((target / ".ftw-lock.json").read_text(encoding="utf-8"))
            self.assertNotIn("AGENTS.md", lock["files"])
            self.assertNotIn("CLAUDE.md", lock["files"])

            # User edits AGENTS.md: check, reinstall, and --force must all preserve it.
            custom = "# My Game Rules\n"
            agents.write_text(custom, encoding="utf-8")
            self.assertEqual(run_installer("check", "--target", str(target)).returncode, 0)
            self.assertEqual(
                run_installer("install", "--profile", "godot-2d", "--target", str(target)).returncode,
                0,
            )
            self.assertEqual(agents.read_text(encoding="utf-8"), custom)
            self.assertEqual(
                run_installer("install", "--profile", "godot-2d", "--target", str(target), "--force").returncode,
                0,
            )
            self.assertEqual(agents.read_text(encoding="utf-8"), custom)

        # Fresh install into a repo that already has AGENTS.md succeeds without --force.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "existing"
            target.mkdir()
            (target / "AGENTS.md").write_text("# Pre-existing\n", encoding="utf-8")
            proc = run_installer("install", "--profile", "godot-2d", "--target", str(target))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual((target / "AGENTS.md").read_text(encoding="utf-8"), "# Pre-existing\n")
            self.assertEqual((target / "CLAUDE.md").read_text(encoding="utf-8"), "@AGENTS.md\n")

        # Existing CLAUDE.md without @AGENTS.md emits a notice; with @AGENTS.md stays quiet.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "no-import"
            target.mkdir()
            (target / "CLAUDE.md").write_text("# Custom CLAUDE\n", encoding="utf-8")
            proc = run_installer("install", "--profile", "godot-2d", "--target", str(target))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("NOTE: kept existing CLAUDE.md", proc.stderr)
            self.assertEqual((target / "CLAUDE.md").read_text(encoding="utf-8"), "# Custom CLAUDE\n")

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "with-import"
            target.mkdir()
            (target / "CLAUDE.md").write_text("@AGENTS.md\n# Extra\n", encoding="utf-8")
            proc = run_installer("install", "--profile", "godot-2d", "--target", str(target))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("NOTE: kept existing CLAUDE.md", proc.stderr)

    def test_profile_switch_prunes_removed_pack_hooks_and_keeps_user_hooks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            self.assertEqual(
                run_installer("install", "--profile", "godot-2d", "--target", str(target)).returncode,
                0,
            )
            sp = target / ".claude" / "settings.json"
            data = json.loads(sp.read_text(encoding="utf-8"))
            data["hooks"]["SessionStart"].append(
                {"hooks": [{"type": "command", "command": "echo custom", "timeout": 5}]}
            )
            sp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

            switched = run_installer("install", "--profile", "web-proto", "--target", str(target))
            self.assertEqual(switched.returncode, 0, switched.stderr)
            self.assertFalse((target / "scripts" / "install-godot.sh").exists())
            merged = json.loads(sp.read_text(encoding="utf-8"))
            cmds = [
                h.get("command", "")
                for entry in merged.get("hooks", {}).get("SessionStart", [])
                for h in entry.get("hooks", [])
            ]
            self.assertNotIn('bash "${CLAUDE_PROJECT_DIR}/scripts/install-godot.sh"', cmds)
            self.assertIn("echo custom", cmds)
            self.assertEqual(run_installer("check", "--target", str(target)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
