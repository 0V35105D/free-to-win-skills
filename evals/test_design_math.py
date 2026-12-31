#!/usr/bin/env python3
"""Tests for tools/design_math/balance.py, game-playtest's check_pins.py and game-godot's engine scripts.

The expected numbers are worked out by hand in the comments, never copied from the tool's output. Each planted
mutant changes one line of a temp copy and has to break exactly the cases named for it.
The Godot tests run the real 4.8 engine in a temp project, with its user folders redirected there too. Without a
Godot 4.8 executable they are skipped, and say so.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BALANCE = REPO_ROOT / "tools" / "design_math" / "balance.py"
SKILLS = REPO_ROOT / "packs" / "godot-core" / "skills"
CHECK_PINS = SKILLS / "game-playtest" / "scripts" / "check_pins.py"
GODOT_SCRIPTS = SKILLS / "game-godot" / "scripts"
sys.dont_write_bytecode = True


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def balance(module, command: str, *args: str, data=None) -> tuple[int, dict]:
    """Run one command in-process. `data` is the JSON document handed over on stdin."""
    out, stdin = io.StringIO(), sys.stdin
    sys.stdin = io.StringIO(data if isinstance(data, str) else json.dumps(data))
    try:
        with contextlib.redirect_stdout(out):
            code = module.main([command, *args, *(["-"] if data is not None else [])])
    finally:
        sys.stdin = stdin
    return code, json.loads(out.getvalue())


def fights(*levels, **extra) -> dict:
    return {"encounters": [{"name": str(i), "intensity": x, **extra.get(f"f{i}", {})} for i, x in enumerate(levels)]}


def options(axe: list, bow: list, picks=(0.5, 0.5)) -> dict:
    rows = {n: {"states": {str(i): v for i, v in enumerate(vs)}, "pick_rate": p} for n, vs, p in zip(("axe", "bow"), (axe, bow), picks)}
    return {"band": 0.5, "options": rows}


def loop(back: float) -> dict:
    """2 ore make 1 bar, 1 bar makes `back` ore: one round returns back / 2."""
    return {"resources": {"ore": {"sources": {"mine": 60}}, "bar": {"sinks": {"forge": 20}}},
            "conversions": {"smelt": {"in": {"ore": 2}, "out": {"bar": 1}}, "melt": {"in": {"bar": 1}, "out": {"ore": back}}}}


def gold(earned: float, spent: float, ratio=(0.7, 0.9)) -> dict:
    return {"resources": {"gold": {"sources": {"quest": earned}, "sinks": {"shop": spent}, "sink_ratio": list(ratio)}}}


# name: (command, arguments, stdin, exit code, {result key: hand-derived value}, {check: verdict})
CASES = {
    # 100 / 12 = 8.33, so 9 hits. 8 gaps of 0.2 s = 1.6 s. The 7th shot needs one reload: 1.6 + 1.5 = 3.1 s.
    "ttk with a reload": ("ttk", "--hp 100 --damage 12 --rate 5 --mag 6 --reload 1.5 --target-max 3.1", None, 0,
                          {"hits": 9, "reloads": 1, "ttk_seconds": 3.1}, {"time to kill": "PASS"}),
    # 60 / 10 = 6 hits use up the magazine exactly: the target is dead before the reload. 5 gaps of 0.5 s = 2.5 s.
    "ttk on the last bullet": ("ttk", "--hp 60 --damage 10 --rate 2 --mag 6 --reload 3 --target-max 2", None, 1,
                               {"hits": 6, "reloads": 0, "ttk_seconds": 2.5}, {"time to kill": "FAIL"}),
    # 1.1 / 0.1 is 11 hits; binary floats make it 11.000000000000002 and so 12. 10 gaps of 0.1 s = 1 s.
    "ttk is exact": ("ttk", "--hp 1.1 --damage 0.1 --rate 10 --target-min 1 --target-max 1", None, 0,
                     {"hits": 11, "ttk_seconds": 1.0}, {"time to kill": "PASS"}),
    "ttk without a target": ("ttk", "--hp 100 --damage 100 --rate 1", None, 3, {"hits": 1, "ttk_seconds": 0}, {"time to kill": "NOT ASSESSED"}),
    # 10 shots of 10 = 100 damage in 5 s of fire + 5 s reload = 10 per second. Half the hits count double: x 1.5 = 15.
    "dps with reload and crits": ("dps", "--damage 10 --rate 2 --mag 10 --reload 5 --crit-chance 0.5 --crit-mult 2 --target-min 15", None, 0,
                                  {"dps": 15}, {"sustained dps": "PASS"}),
    # First pull wins half the time, the second is guaranteed: 0.5 * 1 + 0.5 * 2 = 1.5 pulls, half need the guarantee.
    "pity of two": ("pity", "--chance 0.5 --pity 2 --target-max 2", None, 0,
                    {"expected_pulls": 1.5, "chance_to_need_the_guarantee": 0.5, "worst_case_pulls": 2}, {"expected pulls": "PASS"}),
    # 0.2 * 1 + 0.8 * 0.2 * 2 + 0.64 * 3 = 0.2 + 0.32 + 1.92 = 2.44 pulls; 0.8 * 0.8 = 0.64 need the third.
    "pity of three": ("pity", "--chance 0.2 --pity 3 --target-max 2", None, 1,
                      {"expected_pulls": 2.44, "chance_to_need_the_guarantee": 0.64}, {"expected pulls": "FAIL"}),
    # The axe leads in 4 of 5 states = 80 %, which is the limit itself. In every state the values stay within 50 % of the mean.
    "best in 80 %": ("dominance", "", options([3, 3, 3, 3, 2], [2, 2, 2, 2, 3]), 1, {}, {"best everywhere": "FAIL", "pick rate": "PASS", "spread": "PASS"}),
    "best in 60 %": ("dominance", "", options([3, 3, 3, 2, 2], [2, 2, 2, 3, 3]), 0, {}, {"best everywhere": "PASS"}),
    # 4 and 1 average 2.5: +60 % and -60 % are outside the 50 % band. That is a note, not a failure.
    "outside the band": ("dominance", "", options([4, 2, 2], [1, 3, 3]), 0, {}, {"spread": "PASS_WITH_NOTES"}),
    "picked 75 %": ("dominance", "", options([3, 2, 3], [2, 3, 3], (0.75, 0.25)), 1, {}, {"pick rate": "FAIL", "best everywhere": "PASS"}),
    "picked 74 %": ("dominance", "", options([3, 2, 3], [2, 3, 3], (0.74, 0.26)), 0, {}, {"pick rate": "PASS"}),
    "two states only": ("dominance", "", options([3, 3], [2, 2]), 3, {}, {"best everywhere": "NOT ASSESSED"}),
    # 80 / 100 = 0.8 is inside 0.7 to 0.9; 95 / 100 is above it; 90 / 100 is on the edge.
    "sink ratio inside": ("economy", "", gold(100, 80), 0, {}, {"gold: spent per unit earned": "PASS"}),
    "sink ratio on the edge": ("economy", "", gold(100, 90), 0, {}, {"gold: spent per unit earned": "PASS"}),
    "sink ratio outside": ("economy", "", gold(100, 95), 1, {}, {"gold: spent per unit earned": "FAIL"}),
    "no sink": ("economy", "", {"resources": {"gold": {"sources": {"quest": 5}}}}, 1, {}, {"gold: sink": "FAIL"}),
    "no source": ("economy", "", {"resources": {"gold": {"sinks": {"shop": 5}}}}, 1, {}, {"gold: source": "FAIL"}),
    # 2 ore -> 1 bar -> 3 ore returns 1.5 per ore; -> 2 ore returns 1; -> 1 ore returns 0.5.
    "loop with a profit": ("economy", "", loop(3), 1, {}, {"infinite loop": "FAIL"}),
    "loop that breaks even": ("economy", "", loop(2), 3, {}, {"infinite loop": "PASS_WITH_NOTES"}),
    "loop with a loss": ("economy", "", loop(1), 3, {}, {"infinite loop": "PASS"}),
    # Mean of 1, 1, 1, 1, 6 is 2, and 6 / 2 = 3 is over 2.5. The ones are at 0.5, under 0.7.
    "untaught spike": ("encounters", "", fights(1, 1, 1, 1, 6), 1, {"average": 2}, {"spikes": "FAIL", "lulls": "PASS_WITH_NOTES"}),
    "taught spike": ("encounters", "", fights(1, 1, 1, 1, 6, f1={"teaches": "dodge"}, f4={"needs": "dodge"}), 0, {"average": 2}, {"spikes": "PASS"}),
    "taught the wrong thing": ("encounters", "", fights(1, 1, 1, 1, 6, f3={"teaches": "jump"}, f4={"needs": "dodge"}), 1, {}, {"spikes": "FAIL"}),
    # Mean of 1, 1, 1, 1, 4 is 1.6, and 4 / 1.6 = 2.5 is the limit itself, not over it.
    "spike on the limit": ("encounters", "", fights(1, 1, 1, 1, 4), 0, {"average": 1.6}, {"spikes": "PASS"}),
    "even fights": ("encounters", "", fights(2, 2, 2, 2), 0, {"average": 2}, {"spikes": "PASS", "lulls": "PASS"}),
    "three fights": ("encounters", "", fights(1, 1, 9), 3, {}, {"spikes and lulls": "NOT ASSESSED"}),
    # 0.61 is 11 points off even; 0.6 is exactly 10 and only worth a look; 0.55 is exactly 5 and fine.
    "matchup at 61 %": ("matchups", "", {"win_rates": {"rock": {"paper": 0.61}}}, 1, {}, {"40 to 60 %": "FAIL"}),
    "matchup at 60 %": ("matchups", "", {"win_rates": {"rock": {"paper": 0.6}}}, 0, {}, {"40 to 60 %": "PASS", "45 to 55 %": "PASS_WITH_NOTES"}),
    "matchup at 55 %": ("matchups", "", {"win_rates": {"rock": {"paper": 0.55}}}, 0, {}, {"45 to 55 %": "PASS"}),
    "matchup missing": ("matchups", "", {"win_rates": {"rock": {"paper": 0.5}, "scissors": {"rock": 0.5}}}, 3, {}, {"coverage": "NOT ASSESSED"}),
}


def broken(module) -> dict[str, str]:
    """The cases that don't come out as worked out by hand, with what was wrong."""
    wrong = {}
    for name, (command, args, data, code, values, verdicts) in CASES.items():
        got_code, got = balance(module, command, *args.split(), data=data)
        checks = {c["check"]: c["verdict"] for c in got.get("checks", [])}
        faults = [f"exit {got_code}, not {code}"] if got_code != code else []
        faults += [f"{k} is {got['result'].get(k)}, not {v}" for k, v in values.items() if abs(got["result"].get(k, 1e9) - v) > 1e-9]
        faults += [f"{k} is {checks.get(k)}, not {v}" for k, v in verdicts.items() if checks.get(k) != v]
        if faults:
            wrong[name] = "; ".join(faults)
    return wrong


class TestBalance(unittest.TestCase):
    def test_hand_derived_cases(self) -> None:
        self.assertEqual(broken(load(BALANCE, "balance_real")), {})

    def test_each_planted_mutant_breaks_its_own_cases(self) -> None:
        mutants = [
            ("a reload for every shot", "(hits - 1) // a.mag if", "(hits - 1) if", {"ttk with a reload", "ttk on the last bullet"}),
            ("a reload after the last bullet", "(hits - 1) // a.mag if", "hits // a.mag if", {"ttk on the last bullet"}),
            ("hits rounded down", "math.ceil(a.hp / a.damage)", "math.floor(a.hp / a.damage)", {"ttk with a reload"}),
            ("binary floats", "return Fraction(text)", "return Fraction(float(text))", {"ttk is exact"}),
            ("a gap before the first hit", "Fraction(hits - 1) / a.rate", "Fraction(hits) / a.rate",
             {"ttk with a reload", "ttk on the last bullet", "ttk is exact", "ttk without a target"}),
            ("dps without the reload", "(a.mag / a.rate + a.reload)", "(a.mag / a.rate)", {"dps with reload and crits"}),
            ("crits counted on top", "(a.crit_mult - 1)", "a.crit_mult", {"dps with reload and crits"}),
            ("pity one pull late", "(1 - (1 - p) ** n) / p", "(1 - (1 - p) ** (n + 1)) / p", {"pity of two", "pity of three"}),
            ("guarantee share one pull late", "(1 - p) ** (n - 1)", "(1 - p) ** n", {"pity of two", "pity of three"}),
            ("80 % exclusive", "x >= BEST_SHARE", "x > BEST_SHARE", {"best in 80 %"}),
            ("75 % exclusive", "p >= PICK_SHARE", "p > PICK_SHARE", {"picked 75 %"}),
            ("profit limit", "if g > 1]", "if g > 2]", {"loop with a profit"}),
            ("spike limit inclusive", "level[i] / mean > SPIKE", "level[i] / mean >= SPIKE", {"spike on the limit"}),
            ("any lesson counts", 'any(p.get("teaches") == need', 'any(p.get("teaches")', {"taught the wrong thing"}),
            ("60 % inclusive", "> PATCH", ">= PATCH", {"matchup at 60 %"}),
            ("55 % inclusive", "> WATCH", ">= WATCH", {"matchup at 55 %"}),
            ("missing target passes", 'return check(name, MISSING, "no target given', 'return check(name, PASS, "no target given', {"ttk without a target"}),
        ]
        source = BALANCE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            for i, (name, old, new, cases) in enumerate(mutants):
                with self.subTest(name):
                    self.assertEqual(source.count(old), 1, f"the planted line must exist once: {old}")
                    path = Path(tmp) / f"mutant_{i}.py"
                    path.write_text(source.replace(old, new), encoding="utf-8")
                    self.assertEqual(set(broken(load(path, f"mutant_{i}"))), cases)

    def test_bad_input_is_never_a_verdict(self) -> None:
        module = load(BALANCE, "balance_bad")
        cases = [
            ("ttk", "--hp 100 --damage 0 --rate 5", None), ("ttk", "--hp 100 --damage 5 --rate -1", None),
            ("ttk", "--hp 100 --damage 5 --rate 5 --mag 6", None), ("pity", "--chance 0 --pity 5", None),
            ("pity", "--chance 1.5 --pity 5", None), ("dominance", "", "{not json"), ("dominance", "", []),
            ("dominance", "", {"options": {"axe": {"states": {"a": 1}}}}), ("dominance", "", options([1, 1, 1], [1, 1, 1], (0.9, 0.9))),
            ("economy", "", {"resources": {"gold": {"sources": {"quest": "many"}}}}), ("encounters", "", {"encounters": []}),
            ("matchups", "", {"win_rates": {"a": {"b": 0.6}, "b": {"a": 0.6}}}), ("matchups", "", {"win_rates": {"a": {"b": 60}}}),
        ]
        for command, args, data in cases:
            with self.subTest(command=command, args=args, data=data):
                code, out = balance(module, command, *args.split(), data=data)
                self.assertEqual(code, 2, out)
                self.assertIn("error", out)
                self.assertNotIn("verdict", out)

    def test_command_line_and_the_sample_in_the_reference(self) -> None:
        text = (SKILLS / "game-balance" / "references" / "economy-model.md").read_text(encoding="utf-8")
        sample = re.search(r"^```json\n(.*?)^```", text, re.M | re.S).group(1)
        proc = subprocess.run([sys.executable, "-B", str(BALANCE), "economy", "-"], input=sample, text=True, capture_output=True, timeout=30)
        out = json.loads(proc.stdout)
        # gold: (280 + 40) / (300 + 120) = 0.762, inside 0.7 to 0.9. Ore and bar run through a recipe, which has no rate.
        self.assertAlmostEqual(out["result"]["resources"]["gold"]["sink_ratio"], 320 / 420)
        self.assertIn(("gold: spent per unit earned", "PASS"), [(c["check"], c["verdict"]) for c in out["checks"]])
        self.assertEqual((proc.returncode, out["verdict"]), (3, "NOT ASSESSED"))


BRIEF = """# Brief

## Keep

- the dash feels snappy *(user, 2026-01-10)* · pins: dash_speed 14, dash_time 0.12 s
- the first slime · pins: enemies/slime.tres:speed 40

## Later

- not a pin · pins: other 3
"""
PLAYER = "extends Node\n@export var dash_speed: float = 14.0\nconst dash_time := 0.12  # seconds\n"


class TestPins(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.put("brief.md", BRIEF)
        self.put("game/player.gd", PLAYER)
        self.put("game/enemies/slime.tres", "[resource]\nspeed = 40.0\n")
        self.put("game/enemies/bat.tres", "[resource]\nspeed = 90.0\n")

    def put(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def check(self, script: Path = CHECK_PINS) -> tuple[int, dict]:
        proc = subprocess.run([sys.executable, "-B", str(script), str(self.root / "brief.md"), str(self.root / "game")],
                              text=True, capture_output=True, timeout=30)
        return proc.returncode, json.loads(proc.stdout)

    def by_name(self, out: dict) -> dict:
        return {r["name"]: r["verdict"] for r in out["results"]}

    def test_untouched_values_pass(self) -> None:
        code, out = self.check()
        self.assertEqual((code, out["verdict"], out["pins"]), (0, "PASS", 3), out)

    def test_one_drifted_value_fails_and_is_located(self) -> None:
        self.put("game/player.gd", PLAYER.replace("14.0", "15.0"))
        code, out = self.check()
        self.assertEqual((code, self.by_name(out)), (1, {"dash_speed": "FAIL", "dash_time": "PASS", "speed": "PASS"}))
        found = out["results"][0]["found"]
        self.assertEqual([f["now"] for f in found], ["15.0"])
        self.assertTrue(found[0]["at"].endswith("player.gd:2"), found)

    def test_a_scene_override_is_drift_too(self) -> None:
        self.put("game/player.tscn", '[node name="Player" type="Node"]\ndash_speed = 20.0\n')
        code, out = self.check()
        self.assertEqual((code, self.by_name(out)["dash_speed"]), (1, "FAIL"))

    def test_second_value_on_a_minified_line(self) -> None:
        self.put("game/tuning.json", '{"a":{"dash_speed":14},"b":{"dash_speed":9}}')
        self.assertEqual(self.check()[0], 1)

    def test_missing_computed_or_no_pins_are_not_a_pass(self) -> None:
        for name, text in {"missing": "extends Node\nconst dash_time := 0.12\n", "computed": PLAYER.replace("14.0", "base * 2.0")}.items():
            with self.subTest(name):
                self.put("game/player.gd", text)
                code, out = self.check()
                self.assertEqual((code, self.by_name(out)["dash_speed"]), (3, "NOT ASSESSED"))
        self.put("brief.md", "# Brief\n\n## Keep\n\n- the mood\n")
        self.assertEqual(self.check()[0], 3)

    def test_unreadable_pin_is_bad_input(self) -> None:
        self.put("brief.md", "## Keep\n\n- the dash · pins: dash_speed\n")
        self.assertEqual(self.check()[0], 2)

    def test_planted_bug_in_the_checker_is_noticed(self) -> None:
        source = CHECK_PINS.read_text(encoding="utf-8")
        old = 'f["value"] != want]'
        self.assertEqual(source.count(old), 1)
        self.put("mutant.py", source.replace(old, "False]"))
        self.put("game/player.gd", PLAYER.replace("14.0", "15.0"))
        self.assertEqual(self.check(self.root / "mutant.py")[0], 0, "the drift test must depend on this comparison")


class TestGodotxParser(unittest.TestCase):
    """No engine needed: the text is what Godot 4.8 prints for push_error() in an autoload."""

    TEXT = ("ERROR: save is broken\n   at: push_error (core/variant/variant_utility.cpp:1024)\n"
            "   GDScript backtrace (most recent call first):\n       [0] _init (res://events.gd:4)\n")

    def test_engine_located_errors_are_kept_by_default(self) -> None:
        parse = load(GODOT_SCRIPTS / "_godotx.py", "_godotx").parse_messages
        self.assertEqual([(m["msg"], m["script"]) for m in parse(self.TEXT)], [("save is broken", "res://events.gd:4")])
        self.assertEqual(parse(self.TEXT, keep_engine=False), [])


GODOT = load(GODOT_SCRIPTS / "_godotx.py", "_godotx").find_godot()
GODOT_VERSION = subprocess.run([GODOT, "--version"], text=True, capture_output=True, timeout=60).stdout.strip() if GODOT else ""


@unittest.skipUnless(GODOT_VERSION.startswith("4.8"), f"needs Godot 4.8, found {GODOT_VERSION or 'none'}")
class TestRealGodot(unittest.TestCase):
    ROOT = {"type": "CharacterBody2D", "name": "P"}

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()
        self.home = Path(tmp.name) / "home"
        self.env = {**os.environ, "GAME_GODOT_CACHE": str(self.home / "cache"), "PYTHONDONTWRITEBYTECODE": "1",
                    **{f"XDG_{k}_HOME": str(self.home / k.lower()) for k in ("DATA", "CONFIG", "CACHE")}}
        self.project()

    def project(self, autoload: str = "") -> None:
        self.put("project.godot", 'config_version=5\n\n[application]\n\nconfig/name="probe"\n'
                 'config/features=PackedStringArray("4.8")\n' + (f"\n[autoload]\n\n{autoload}\n" if autoload else ""))

    def put(self, name: str, text: str) -> None:
        (self.root / name).write_text(text, encoding="utf-8")

    def script(self, name: str, *args: str, **env: str) -> tuple[int, dict]:
        proc = subprocess.run([sys.executable, str(GODOT_SCRIPTS / name), *args], cwd=self.root, env={**self.env, **env},
                              text=True, capture_output=True, timeout=300)
        self.assertTrue(proc.stdout.strip(), proc.stderr)
        return proc.returncode, json.loads(proc.stdout)

    def test_gd_check_clean_then_type_error(self) -> None:
        self.put("a.gd", "class_name Probe\nextends Node\n\nfunc double(x: int) -> int:\n\treturn x * 2\n")
        code, out = self.script("gd_check.py")
        self.assertEqual((code, out["ok"], out["checked"], out["errors"]), (0, True, 1, []), out)
        self.put("b.gd", 'extends Node\n\nfunc _ready() -> void:\n\tvar n: int = "three"\n\tprint(n)\n')
        code, out = self.script("gd_check.py")
        self.assertEqual((code, out["ok"], out["checked"]), (1, False, 2))
        self.assertEqual({(e["file"], e["line"]) for e in out["errors"]}, {("res://b.gd", 4)}, out)

    def test_gd_check_keeps_errors_reported_from_engine_code(self) -> None:
        self.put("a.gd", "extends Node\n")
        self.project('Gone="*res://gone.gd"')
        code, out = self.script("gd_check.py")
        self.assertEqual(code, 1)
        self.assertTrue(any("gone.gd" in e["msg"] for e in out["errors"]), out)
        self.project('Events="*res://events.gd"')
        self.put("events.gd", 'extends Node\n\nfunc _init() -> void:\n\tpush_error("save is broken")\n')
        code, out = self.script("gd_check.py")
        self.assertEqual(code, 1)
        self.assertTrue(any("save is broken" in e["msg"] and e.get("script") == "res://events.gd:4" for e in out["errors"]), out)

    def edit(self, *ops: dict, **spec: dict) -> tuple[int, dict]:
        return self.script("scene_edit.py", json.dumps({"scene": "res://p.tscn", "ops": list(ops), **spec}))

    def test_scene_edit_creates_edits_and_keeps_the_uid(self) -> None:
        shape = {"op": "add", "parent": ".", "type": "CollisionShape2D", "name": "Col", "props": {
            "shape": {"new": "CircleShape2D", "radius": 6}, "position": [3, 4]}}
        code, out = self.edit(shape, root=self.ROOT)
        self.assertEqual((code, out["ok"], out["created"], out["saved"]), (0, True, True, True), out)
        first = (self.root / "p.tscn").read_text(encoding="utf-8")
        self.assertIn('[node name="Col" type="CollisionShape2D" parent="."', first)
        self.assertIn("position = Vector2(3, 4)", first)
        self.assertIn("radius = 6.0", first)
        uid = re.search(r'uid="(uid://\w+)"', first).group(1)
        code, out = self.edit({"op": "set", "node": "Col", "props": {"disabled": True}})
        self.assertEqual((code, out["created"], out["saved"]), (0, False, True), out)
        second = (self.root / "p.tscn").read_text(encoding="utf-8")
        self.assertIn("disabled = true", second)
        self.assertIn(f'uid="{uid}"', second.splitlines()[0])

    def test_scene_edit_saves_nothing_after_a_bad_op(self) -> None:
        self.assertEqual(self.edit(root=self.ROOT)[0], 0)
        before = (self.root / "p.tscn").read_bytes()
        good = {"op": "add", "parent": ".", "type": "Node2D", "name": "Good"}
        for bad in ({"op": "explode"}, {"op": "add", "parent": ".", "type": "NoSuchClass", "name": "X"}, {"op": "instance", "parent": ".", "scene": "res://no.tscn"}):
            with self.subTest(bad["op"]):
                code, out = self.edit(good, bad)
                self.assertEqual((code, out["ok"], out["saved"]), (1, False, False), out)
                self.assertTrue(out["errors"])
                self.assertEqual((self.root / "p.tscn").read_bytes(), before)

    def test_scene_edit_never_rebuilds_a_scene_that_exists(self) -> None:
        """Upstream made a new root whenever the spec had one, which silently threw the saved scene away."""
        node = {"op": "add", "parent": ".", "type": "Node2D", "name": "Kept"}
        self.assertEqual(self.edit(node, root=self.ROOT)[0], 0)
        before = (self.root / "p.tscn").read_bytes()
        for spec in ({"root": self.ROOT}, {"inherits": "res://p.tscn"}):
            code, out = self.edit(**spec)
            self.assertEqual((code, out["saved"]), (1, False), out)
            self.assertIn("exists", out["errors"][0])
            self.assertEqual((self.root / "p.tscn").read_bytes(), before)

    def test_api_lookup_works_offline_and_only_online_uses_the_network(self) -> None:
        dead = {k: "http://127.0.0.1:9" for k in ("http_proxy", "https_proxy", "HTTPS_PROXY", "ALL_PROXY")}
        code, out = self.script("api_lookup.py", "AStarGrid2D.get_id_path", **dead)
        self.assertEqual(code, 0, out)
        self.assertIn("allow_partial_path", json.dumps(out))
        code, out = self.script("api_lookup.py", "--online", **dead)
        self.assertEqual((code, out["ok"]), (1, False), "with the network cut, --online has to fail, or this test proves nothing")

    def test_every_code_block_of_the_references_compiles(self) -> None:
        self.project('Events="*res://events.gd"')
        self.put("events.gd", "extends Node\n\nsignal player_died\nsignal score_changed(score: int)\n")
        blocks = 0
        for path in sorted((GODOT_SCRIPTS.parent / "references").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            for m in re.finditer(r"^```gdscript\n(.*?)^```", text, re.M | re.S):
                self.put(f"{path.stem.replace('-', '_')}_{text[: m.start()].count(chr(10)) + 1}.gd", m.group(1))
                blocks += 1
        self.assertGreater(blocks, 100)
        code, out = self.script("gd_check.py")
        self.assertEqual((code, out["checked"], out["errors"]), (0, blocks + 1, []))


if __name__ == "__main__":
    unittest.main()
