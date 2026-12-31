#!/usr/bin/env python3
"""Runs the Godot kit on throwaway projects: every planted fault must fail for its own reason.

Needs a real Godot 4.8 on PATH. The compositor capture tests also need gamescope with a working GPU.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "kit"

PROJECT = """config_version=5
[application]
config/name="fixture"
run/main_scene="res://main.tscn"
[autoload]
Score="*res://score.gd"
[debug]
gdscript/warnings/untyped_declaration=2
[display]
window/size/viewport_width=320
window/size/viewport_height=180
[input]
jump={
"deadzone": 0.5,
"events": []
}
"""

SCORE = """extends Node
var ticks: int = 0
func _physics_process(_delta: float) -> void:
	ticks += 1
"""

MAIN_GD = """extends Node2D
var clicks: int = 0
var jumps: int = 0
var seen: int = 0
func _ready() -> void:
	($Buy as Button).pressed.connect(func() -> void: clicks += 1)
func _physics_process(_delta: float) -> void:
	($Hero as Node2D).position.x += 2.0
	if Input.is_action_just_pressed("jump"):
		jumps += 1
func _input(event: InputEvent) -> void:
	if event.is_action_pressed("jump"):
		seen += 1
"""

MAIN_TSCN = """[gd_scene load_steps=2 format=3]
[ext_resource type="Script" path="res://main.gd" id="1"]
[node name="Main" type="Node2D"]
script = ExtResource("1")
[node name="Hero" type="Node2D" parent="."]
[node name="Buy" type="Button" parent="."]
offset_left = 180.0
offset_top = 100.0
offset_right = 280.0
offset_bottom = 140.0
text = "Buy"
[node name="Under" type="Button" parent="."]
offset_left = 20.0
offset_top = 20.0
offset_right = 80.0
offset_bottom = 50.0
[node name="Cover" type="ColorRect" parent="."]
offset_left = 10.0
offset_top = 10.0
offset_right = 90.0
offset_bottom = 60.0
"""

SHAPE = "@abstract class_name Shape\nextends RefCounted\n@abstract func area() -> float\n"

GOOD_SHADER = "shader_type canvas_item;\nuniform float amount = 0.5;\nvoid fragment() { COLOR = vec4(amount); }\n"
BAD_SHADER = "shader_type canvas_item;\nvoid fragment() { COLOR = vec3(1.0); }\n"

TEST_OK = """extends RefCounted
var tree: SceneTree
func _init(scene_tree: SceneTree) -> void:
	tree = scene_tree
func test_autoload_is_ready_and_named() -> bool:
	return Score.is_node_ready()
func test_frees_what_it_adds() -> bool:
	var node: Node = Node.new()
	tree.root.add_child(node)
	await tree.process_frame
	node.queue_free()
	return node.is_inside_tree()
"""


def suite(body: str) -> str:
    return "extends RefCounted\nfunc _init(_tree: SceneTree) -> void:\n\tpass\n" + body


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def shim(folder: Path, name: str, body: str) -> None:
    """Puts a fake command on PATH."""
    write(folder / name, "#!/usr/bin/env bash\n" + body).chmod(0o755)


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"fixture changed: {old!r} is not in {path.name}"
    path.write_text(text.replace(old, new), encoding="utf-8")


def make_game(root: Path) -> Path:
    """A clean game with the kit installed. Returns its game/ folder."""
    shutil.copytree(KIT, root, dirs_exist_ok=True)
    game = root / "game"
    write(game / "project.godot", PROJECT)
    write(game / "score.gd", SCORE)
    write(game / "main.gd", MAIN_GD)
    write(game / "main.tscn", MAIN_TSCN)
    write(game / "shape.gd", SHAPE)
    write(game / "good.gdshader", GOOD_SHADER)
    write(game / "tests/test_ok.gd", TEST_OK)
    return game


def run(
    command: list[str | Path], shims: Path | None = None, timeout: int = 180, **env: str
) -> tuple[int, str]:
    path = os.environ["PATH"] if shims is None else f"{shims}:{os.environ['PATH']}"
    done = subprocess.run(
        [str(part) for part in command],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        env={**os.environ, "PATH": path, **env},
        check=False,
    )
    return done.returncode, done.stdout


def godot(game: Path, *args: str | Path) -> tuple[int, str]:
    return run(["timeout", "-k", "5", "60", "godot", "--headless", "--path", game, *args])


def _new(name: str, text: str) -> Callable[[Path, Path], None]:
    return lambda game, _shims: write(game / name, text) and None


def _autoload(body: str) -> Callable[[Path, Path], None]:
    return _new("score.gd", "extends Node\n" + body)


def _project(old: str, new: str) -> Callable[[Path, Path], None]:
    return lambda game, _shims: edit(game / "project.godot", old, new)


def _corrupt_image(game: Path, _shims: Path) -> None:
    (game / "broken.png").write_bytes(b"\x89PNG\r\n\x1a\nnot a picture")


def _stale_bad_import(game: Path, shims: Path) -> None:
    # Godot does not retry a failed import, so later runs are quiet and only valid=false shows it.
    _corrupt_image(game, shims)
    godot(game, "--import")


def _hang(game: Path, shims: Path) -> None:
    write(game / "tests/test_fault.gd", suite("func test_it() -> bool:\n\twhile true:\n\t\tpass\n\treturn true\n"))
    # Only the runner's own `timeout -k 5 300` is shortened, so check.sh must really use it.
    real = shutil.which("timeout")
    shim(
        shims,
        "timeout",
        'if [[ "$*" == "-k 5 300 "*"res://tests/run.gd" ]]; then shift 3; set -- -k 5 10 "$@"; fi\n'
        f'exec {real} "$@"\n',
    )


def _wrong_version(_game: Path, shims: Path) -> None:
    real = shutil.which("godot")
    shim(shims, "godot", f'[ "$1" = --version ] && {{ echo 4.7.1.stable.official.abc; exit 0; }}\nexec {real} "$@"\n')


def _official_version(_game: Path, shims: Path) -> None:
    real = shutil.which("godot")
    shim(shims, "godot", f'[ "$1" = --version ] && {{ echo 4.8.stable.official.abc; exit 0; }}\nexec {real} "$@"\n')


IMPORT = r"FAIL: import logged an error or a leak"

# name: (plant the fault, what the output must say)
FAULTS: dict[str, tuple[Callable[[Path, Path], None], str]] = {
    "helper_crash": (
        _new(
            "tests/test_fault.gd",
            suite("func _help() -> void:\n\tvar node: Node = null\n\tnode.queue_free()\n"
                  "func test_it() -> bool:\n\t_help()\n\treturn true\n"),
        ),
        r"on a null value[\s\S]*FAIL test_fault\.gd test_it: engine error logged",
    ),
    "untyped_variable": (_new("fault.gd", "extends Node\nvar x = 1\n"), r'Variable "x" has no static type[\s\S]*FAIL load res://fault\.gd'),
    "parse_error": (_new("fault.gd", "extends Node\nfunc (\n"), r"Parse Error[\s\S]*FAIL load res://fault\.gd"),
    "corrupt_image": (_corrupt_image, r"broken\.png[\s\S]*" + IMPORT),
    "corrupt_image_imported_before": (_stale_bad_import, r"game/broken\.png\.import\nFAIL: the files above did not import"),
    "no_tests": (lambda game, _: (game / "tests/test_ok.gd").unlink(), r"FAIL no test passed\n0 passed, 1 failed"),
    "suite_without_tests": (_new("tests/test_fault.gd", suite("")), r"FAIL res://tests/test_fault\.gd: no test_\* method"),
    "void_return": (
        _new("tests/test_fault.gd", suite("func test_it() -> void:\n\tpass\n")),
        r"FAIL test_fault\.gd test_it: returned <null>, not true",
    ),
    "false_return": (
        _new("tests/test_fault.gd", suite("func test_it() -> bool:\n\treturn false\n")),
        r"FAIL test_fault\.gd test_it: returned false, not true",
    ),
    "autoload_parse_error": (_autoload("func (\n"), r"Parse Error[\s\S]*score\.gd[\s\S]*FAIL"),
    "hang": (_hang, r"FAIL: tests timed out"),
    "autoload_push_error_in_ready": (
        _autoload('func _ready() -> void:\n\tpush_error("planted")\n'),
        r"planted[\s\S]*FAIL startup: engine error logged",
    ),
    "autoload_error_in_process": (
        _autoload('func _process(_delta: float) -> void:\n\tpush_error("planted")\n'),
        r"planted[\s\S]*FAIL (frame loop: engine error logged outside a test|test_ok\.gd \w+: engine error logged)",
    ),
    "missing_autoload": (lambda game, _: (game / "score.gd").unlink(), r"score\.gd[\s\S]*FAIL"),
    "load_time_error": (
        _new("fault.gd", 'extends Node\nstatic func _static_init() -> void:\n\tpush_error("planted")\n'),
        r"planted[\s\S]*FAIL load res://fault\.gd: engine error logged while loading",
    ),
    "missing_scene_script": (
        _new("fault.tscn", MAIN_TSCN.replace("res://main.gd", "res://nope.gd")),
        r"nope\.gd[\s\S]*FAIL load res://fault\.tscn: engine error logged while loading",
    ),
    "unknown_node_type": (
        _new("fault.tscn", MAIN_TSCN.replace('"Hero" type="Node2D"', '"Hero" type="NopeNode"')),
        r"FAIL load res://fault\.tscn: unknown node type NopeNode",
    ),
    "bad_shader": (
        _new("fault.gdshader", BAD_SHADER),
        r"SHADER ERROR[\s\S]*FAIL load res://fault\.gdshader: engine error logged while loading",
    ),
    "bad_shader_in_material": (
        _new(
            "fault.tres",
            '[gd_resource type="ShaderMaterial" load_steps=2 format=3]\n[sub_resource type="Shader" id="1"]\n'
            f'code = "{BAD_SHADER}"\n[resource]\nshader = SubResource("1")\n',
        ),
        r"SHADER ERROR[\s\S]*FAIL load res://fault\.tres: engine error logged while loading",
    ),
    "leaked_node": (
        _new("tests/test_fault.gd", suite("func test_it() -> bool:\n\treturn Node.new() != null\n")),
        r"FAIL test_fault\.gd test_it: leaked 1 orphan node\(s\)",
    ),
    "leaked_object": (
        _new("tests/test_fault.gd", suite("func test_it() -> bool:\n\treturn Object.new() != null\n")),
        r"3 passed, 0 failed[\s\S]*leaked at exit[\s\S]*FAIL: tests logged an error or a leak",
    ),
    "early_quit": (
        _autoload("func _ready() -> void:\n\tget_tree().quit(0)\n"),
        r"FAIL: no 'N passed, 0 failed' line from the runner",
    ),
    "removed_typing_rule": (
        _project("gdscript/warnings/untyped_declaration=2\n", ""),
        r"FAIL project\.godot: debug/gdscript/warnings/untyped_declaration must be 2",
    ),
    "warnings_turned_off": (
        _project("gdscript/warnings/untyped_declaration=2\n", "gdscript/warnings/untyped_declaration=2\ngdscript/warnings/enable=false\n"),
        r"FAIL project\.godot: debug/gdscript/warnings/untyped_declaration must be 2",
    ),
    "wrong_godot_version": (_wrong_version, r"FAIL: need Godot 4\.8\.stable, found '4\.7\.1\.stable\.official\.abc'"),
}

PASSES: dict[str, Callable[[Path, Path], None]] = {
    "clean": lambda _game, _shims: None,  # Includes an @abstract script, a scene and a named autoload.
    "official_build": _official_version,
}


def check(plant: Callable[[Path, Path], None]) -> tuple[int, str]:
    with tempfile.TemporaryDirectory(prefix="godot-kit-") as folder:
        root, shims = Path(folder, "repo"), Path(folder, "bin")
        shims.mkdir()
        plant(make_game(root), shims)
        return run([root / "scripts/check.sh"], shims)


def setUpModule() -> None:
    # Not a skip: without Godot this file proves nothing.
    version = run(["godot", "--version"])[1].strip() if shutil.which("godot") else "none"
    if not version.startswith("4.8.stable."):
        raise RuntimeError(f"these tests need Godot 4.8.stable on PATH, found {version}")


class CheckTests(unittest.TestCase):
    results: dict[str, tuple[int, str]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        plants = {**{name: plant for name, (plant, _) in FAULTS.items()}, **PASSES}
        with ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 2) // 2)) as pool:
            cls.results = dict(zip(plants, pool.map(check, plants.values())))


def _fault_test(name: str) -> Callable[[CheckTests], None]:
    def test(self: CheckTests) -> None:
        code, output = self.results[name]
        self.assertEqual(code, 1, output)
        self.assertRegex(output, FAULTS[name][1])

    return test


def _pass_test(name: str) -> Callable[[CheckTests], None]:
    def test(self: CheckTests) -> None:
        code, output = self.results[name]
        self.assertEqual((code, output), (0, "2 passed, 0 failed\n"))

    return test


for _name in FAULTS:
    setattr(CheckTests, f"test_fault_{_name}", _fault_test(_name))
for _name in PASSES:
    setattr(CheckTests, f"test_pass_{_name}", _pass_test(_name))


class TempCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="godot-kit-")
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.shims = self.tmp / "bin"
        self.shims.mkdir()


class ModeATests(TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.game = make_game(self.tmp / "repo")
        godot(self.game, "--import")

    def boot(self, *args: str) -> list[str | Path]:
        return ["timeout", "-k", "5", "60", "godot", "--headless", "--fixed-fps", "60", "--path", self.game,
                "--script", "res://debug/boot.gd", *args]

    def send(self, agent: Path, number: int, *commands: object) -> None:
        name = f"{number:04}.jsonl"
        partial = agent / (name + ".tmp")
        partial.write_text("\n".join(c if isinstance(c, str) else json.dumps(c) for c in commands), encoding="utf-8")
        partial.rename(agent / name)

    def wait_done(self, agent: Path, number: int) -> None:
        deadline = time.monotonic() + 30
        while not (agent / "done" / f"{number:04}.jsonl").exists():
            self.assertLess(time.monotonic(), deadline, f"command file {number} was never finished")
            time.sleep(0.02)

    def drive(self, agent: Path, batches: list[list[object]], pause: float = 0.0) -> tuple[int, str, list[dict]]:
        agent.mkdir()
        with subprocess.Popen(
            [str(p) for p in self.boot("--", f"--agent-dir={agent}")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        ) as process:
            try:
                for number, batch in enumerate(batches, 1):
                    time.sleep(pause)
                    self.send(agent, number, *batch)
                    self.wait_done(agent, number)
                output = process.communicate(timeout=60)[0]
            finally:
                process.kill()
        trace = [json.loads(line) for line in (agent / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
        return process.returncode, output, trace

    SCRIPT = [
        [{"cmd": "step", "args": [10]}],
        [{"cmd": "action", "args": ["jump", "down"]}],  # Its one tick must be enough for the game to see it.
        [{"cmd": "action", "args": ["jump", "up"]}],
        [{"cmd": "click", "args": ["Main/Buy"]}],
        [{"cmd": "waitfor", "args": ["Main/Hero:position:x >= 60", 100]}],
        [{"cmd": "trace", "args": [2, ["Main/Hero:position:x", "Score:ticks"]]}],
        [{"cmd": "dump"}],
        [{"cmd": "quit"}],
    ]

    def test_command_files_drive_the_game_and_it_never_runs_ahead(self) -> None:
        code, output, trace = self.drive(self.tmp / "slow", self.SCRIPT, pause=0.2)
        self.assertEqual(code, 0, output)
        self.assertNotIn("ERROR", output)
        self.assertEqual([line["ok"] for line in trace], [True] * 8)
        self.assertEqual([line["seq"] for line in trace], [1, 2, 3, 4, 5, 6, 7, 8])
        # 10 steps, 1 tick per action, 2 per click, then the hero (2 px a tick) needs 30 in all.
        self.assertEqual([line["tick"] for line in trace], [10, 11, 12, 14, 30, 32, 32, 32])
        self.assertEqual(trace[4]["data"], {"ticks": 16, "value": 60.0})
        self.assertEqual(trace[5]["data"]["rows"], [[31, 62.0, 31], [32, 64.0, 32]])
        nodes = {node["path"]: node for node in trace[6]["data"]["nodes"]}
        self.assertEqual(nodes["/root/Main"]["vars"], {"clicks": 1, "jumps": 1, "seen": 1})
        self.assertEqual(nodes["/root/Main/Buy"]["text"], "Buy")
        self.assertEqual(nodes["/root/Score"]["vars"], {"ticks": 32})

        # The same commands at another speed give the same answers.
        self.assertEqual(self.drive(self.tmp / "fast", self.SCRIPT)[2], trace)

    def test_bad_commands_fail_without_stopping_the_driver(self) -> None:
        cases = [
            ({"cmd": "waitfor", "args": ["Main:clicks == 9", 5]}, "not met after 5 ticks, last value 0"),
            ({"cmd": "waitfor", "args": ["Main:nope == 9", 5]}, "no such property"),
            ({"cmd": "waitfor", "args": ["Main:clicks", 5]}, "bad condition"),
            ({"cmd": "waitfor", "args": ["Main/Buy:text > 5", 5]}, "needs two numbers"),
            ({"cmd": "action", "args": ["fly", "down"]}, "no such action"),
            ({"cmd": "click", "args": ["Main/Nope"]}, "no such Control or Node2D"),
            ({"cmd": "click", "args": ["Main/Under"]}, "the pointer hits /root/Main/Cover instead"),
            ({"cmd": "step", "args": [0]}, "argument 1 is not valid"),
            ({"cmd": "step", "args": []}, "takes 1 argument"),
            ({"cmd": "shot", "args": ["a.png"]}, "headless Godot draws nothing"),
            ({"cmd": "shot", "args": ["../a.png"]}, "plain file name"),
            ({"cmd": "eval", "args": ["OS.kill(1)"]}, "unknown verb"),
            ([], "expected"),
            ("{not json", "bad JSON"),
        ]
        code, output, trace = self.drive(self.tmp / "bad", [[c for c, _ in cases], [{"cmd": "quit"}]])
        self.assertEqual(code, 1, output)  # quit reports the failed commands.
        self.assertNotIn("ERROR", output)
        self.assertEqual(len(trace), len(cases) + 1)
        for line, (_, message) in zip(trace, cases):
            self.assertFalse(line["ok"])
            self.assertIn(message, line["error"])
        self.assertEqual((trace[-1]["ok"], trace[-1]["tick"]), (True, 5))

    def test_unfinished_tmp_file_is_left_alone(self) -> None:
        agent = self.tmp / "agent"
        agent.mkdir()
        write(agent / "0001.jsonl.tmp", '{"cmd":"st')
        self.send(agent, 2, {"cmd": "quit"})
        self.assertEqual(run(self.boot("--", f"--agent-dir={agent}"))[0], 0)
        self.assertTrue((agent / "0001.jsonl.tmp").exists())

    def test_refuses_to_start_without_a_fresh_absolute_agent_dir(self) -> None:
        used = self.tmp / "used"
        write(used / "trace.jsonl", "")
        for args, message in (
            ([], "pass -- --agent-dir="),
            (["--", "--agent-dir=relative"], "pass -- --agent-dir="),
            (["--", "--agent-dir=res://agent"], "pass -- --agent-dir="),
            (["--", f"--agent-dir={used}"], "the agent folder already holds an earlier run"),
        ):
            with self.subTest(args=args):
                code, output = run(self.boot(*args))
                self.assertEqual(code, 1, output)
                self.assertIn(f"FAIL boot: {message}", output)

    def test_kit_never_registers_the_driver_as_an_autoload(self) -> None:
        self.assertEqual([p for p in KIT.rglob("project.godot")], [])


class ScanPackTests(TempCase):
    def export(self, game: Path, name: str, exclude: str) -> Path:
        write(
            game / "export_presets.cfg",
            '[preset.0]\nname="Linux"\nplatform="Linux"\nrunnable=true\nexport_filter="all_resources"\n'
            f'include_filter=""\nexclude_filter="{exclude}"\nexport_path=""\nscript_export_mode=2\n'
            '[preset.0.options]\nbinary_format/architecture="x86_64"\n',
        )
        pack = self.tmp / name
        code, output = godot(game, "--export-pack", "Linux", pack)
        self.assertEqual((code, pack.is_file()), (0, True), output)
        return pack

    def scan(self, *targets: Path) -> tuple[int, str]:
        return run([sys.executable, KIT / "scripts/scan-pack.py", *targets])

    def test_real_exports(self) -> None:
        game = make_game(self.tmp / "repo")
        godot(game, "--import")
        for suffix in ("pck", "zip"):
            leaky = self.export(game, f"leaky.{suffix}", "")
            clean = self.export(game, f"clean.{suffix}", "debug/*")
            code, output = self.scan(leaky)
            self.assertEqual(code, 1, output)
            self.assertRegex(output, r"debug/boot\.gdc?[^\n]*: is in a debug/ folder")
            self.assertRegex(output, r"debug/agent_bridge\.gdc?[^\n]*: is in a debug/ folder")
            code, output = self.scan(clean)
            self.assertEqual(code, 0, output)
            self.assertIn("OK: no debug driver", output)

        # The same packs hidden inside a binary and inside a build folder.
        leaky, clean = self.tmp / "leaky.pck", self.tmp / "clean.pck"
        data = leaky.read_bytes()
        build = self.tmp / "build"
        build.mkdir()
        shutil.copy(clean, build / "game.pck")
        self.assertEqual(self.scan(build)[0], 0)
        (build / "game.x86_64").write_bytes(b"\x7fELF" + data + struct.pack("<Q", len(data)) + b"GDPC")
        code, output = self.scan(build)
        self.assertEqual(code, 1, output)
        self.assertIn("game.x86_64 > debug/", output)

    @unittest.skipIf(sys.version_info < (3, 14), "reading compressed scripts needs Python 3.14")
    def test_reference_from_a_shipped_script(self) -> None:
        game = make_game(self.tmp / "repo")
        write(game / "cheat.gd", 'extends Node\nfunc go() -> Resource:\n\treturn load("res://debug/boot.gd")\n')
        godot(game, "--import")
        code, output = self.scan(self.export(game, "ref.pck", "debug/*"))
        self.assertEqual(code, 1, output)
        self.assertRegex(output, r"cheat\.gdc: refers to boot\.gd")

    def test_unreadable_input_is_never_clean(self) -> None:
        empty = self.tmp / "empty"
        empty.mkdir()
        header = struct.pack("<4s5I2Q", b"GDPC", 4, 4, 8, 0, 1, 112, 112).ljust(200, b"\0")
        (self.tmp / "encrypted.pck").write_bytes(header)
        (self.tmp / "cut.pck").write_bytes(header[:60])
        (self.tmp / "text.pck").write_bytes(b"hello")
        for target, reason in (
            (empty, "folder is empty"),
            (self.tmp / "encrypted.pck", "encrypted"),
            (self.tmp / "cut.pck", "could not be read"),
            (self.tmp / "text.pck", "not a Godot pack"),
            (self.tmp / "missing.pck", "could not be read"),
        ):
            with self.subTest(target=target.name):
                code, output = self.scan(target)
                self.assertEqual(code, 1, output)
                self.assertIn(reason, output)
        self.assertEqual(self.scan()[0], 1)

    def test_similar_names_are_fine(self) -> None:
        write(self.tmp / "out/scenes/reboot.gd", 'print("debug/gdscript/warnings")')
        self.assertEqual(self.scan(self.tmp / "out")[0], 0)

    def test_missing_zstd_returns_not_verified_exit_2(self) -> None:
        game = make_game(self.tmp / "repo")
        write(game / "clean.gd", "extends Node\nfunc ok() -> int:\n\treturn 1\n")
        godot(game, "--import")
        pack = self.export(game, "compressed.pck", "debug/*")
        probe = (
            "import importlib.util, sys; "
            f"spec = importlib.util.spec_from_file_location('scan_pack', {str(KIT / 'scripts/scan-pack.py')!r}); "
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
            "mod.zstd = None; "
            f"sys.exit(mod.main([{str(pack)!r}]))"
        )
        code, output = run([sys.executable, "-c", probe])
        self.assertEqual(code, 2, output)
        self.assertIn("NOT VERIFIED", output)
        self.assertNotIn("OK:", output)


def _can_capture() -> bool:
    if shutil.which("gamescope") is None:
        return False
    log = run(["timeout", "-k", "5", "30", "gamescope", "--backend", "headless", "--", "echo", "ALIVE"])[1]
    return "ALIVE" in log


class CaptureTests(TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.root = self.tmp / "repo"
        self.game = make_game(self.root)
        self.out = self.tmp / "shots" / "shot.png"

    def capture(self, *args: str | Path, path: str | None = None) -> tuple[int, str]:
        env = {} if path is None else {"PATH": path}
        return run([self.root / "scripts/capture.sh", "--out", self.out, *args], self.shims, **env)

    def test_missing_gamescope_is_not_verified(self) -> None:
        for tool in ("bash", "dirname", "godot"):
            (self.shims / tool).symlink_to(shutil.which(tool))
        code, output = self.capture(path=str(self.shims))
        self.assertEqual((code, output), (3, "NOT VERIFIED: gamescope missing\n"))

    def test_gamescope_exit_code_proves_nothing(self) -> None:
        for body, reason in (
            ("exit 0\n", "no FTW_CAPTURE_OK line"),
            (f'echo "FTW_CAPTURE_OK {self.out} 1280x720 true"\n', "was not written"),
            (f'echo "FTW_CAPTURE_OK {self.out} 1280x720 false"\n', "no FTW_CAPTURE_OK line"),
            ("exit 7\n", "gamescope exited with 7"),
        ):
            with self.subTest(body=body):
                shim(self.shims, "gamescope", body)
                write(self.out, "an old screenshot")
                code, output = self.capture()
                self.assertEqual(code, 1, output)
                self.assertIn(reason, output)
                self.assertFalse(self.out.exists())

    def test_bad_usage(self) -> None:
        for args in (["--frames", "0"], ["--width", "x"], ["--movie", "a.mp4"], ["--nope", "1"], ["--scene"]):
            with self.subTest(args=args):
                self.assertEqual(self.capture(*args)[0], 2)

    def test_real_captures(self) -> None:
        if not _can_capture():
            self.skipTest("gamescope cannot start here, so the real capture is NOT VERIFIED")
        godot(self.game, "--import")
        movie = self.tmp / "shots" / "clip.avi"
        size = ("--width", "320", "--height", "180", "--frames", "20")
        code, output = self.capture(*size, "--movie", movie)
        self.assertEqual(code, 0, output)
        self.assertEqual(output, f"FTW_CAPTURE_OK {self.out} 320x180 true\n")
        data = self.out.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", data[16:24]), (320, 180))
        self.assertEqual(movie.read_bytes()[:4], b"RIFF")

        write(self.game / "blank.tscn", '[gd_scene format=3]\n[node name="Blank" type="Node2D"]\n')
        for scene, reason in (("res://blank.tscn", "the frame is blank"), ("res://nope.tscn", "could not open the scene")):
            with self.subTest(scene=scene):
                code, output = self.capture(*size, "--scene", scene)
                self.assertEqual(code, 1, output)
                self.assertIn(reason, output)
                self.assertFalse(self.out.exists())


class InstallGodotTests(TempCase):
    def install(self, curl: str, remote: str = "true") -> tuple[int, str]:
        shim(self.shims, "curl", f'echo "$*" > "{self.tmp}/curl-args"\n{curl}')
        return run([KIT / "scripts/install-godot.sh"], self.shims, HOME=str(self.tmp), CLAUDE_CODE_REMOTE=remote,
                   CLAUDE_ENV_FILE=str(self.tmp / "env"))

    def test_failures_are_told_on_stdout_and_install_nothing(self) -> None:
        save = 'while [ "$1" != -o ]; do shift; done; echo tampered > "$2"\n'
        for curl, reason in (("exit 28\n", "the download failed"), (save, "the download has the wrong SHA-512")):
            with self.subTest(reason=reason):
                code, output = self.install(curl)
                # Claude Code only passes a SessionStart hook's stdout on when the hook exits 0.
                self.assertEqual(code, 0)
                self.assertEqual(output, f"Godot 4.8 was NOT installed: {reason}. "
                                         "scripts/check.sh cannot pass in this session.\n")
                self.assertFalse((self.tmp / ".local/bin/godot").exists())
        args = (self.tmp / "curl-args").read_text()
        self.assertIn("--connect-timeout 15 --max-time 240", args)

    def test_does_nothing_outside_the_cloud(self) -> None:
        self.assertEqual(self.install("exit 28\n", remote=""), (0, ""))
        self.assertFalse((self.tmp / "curl-args").exists())


if __name__ == "__main__":
    unittest.main()
