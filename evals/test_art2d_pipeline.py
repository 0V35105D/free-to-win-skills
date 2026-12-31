#!/usr/bin/env python3
"""Class-0 2D art pipeline: isolation, unit, planted-defect and real Godot 4.8 round-trip tests.

Needs Pillow and numpy (uv group art2d). The Godot tests are skipped, loudly, without a 4.8 binary.
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE = REPO_ROOT / "tools" / "art2d"
SKILL = REPO_ROOT / "packs" / "art-2d" / "skills" / "game-art-2d"
sys.path.insert(0, str(REPO_ROOT / "tools"))

from art2d import cli  # noqa: E402
from art2d.codeart import autotile, pixelspec  # noqa: E402
from art2d.core import colour, regions, schema  # noqa: E402
from art2d.core.io import InputError, load_rgba, png_bytes, sha256_bytes  # noqa: E402
from art2d.core.resample import place  # noqa: E402
from art2d.mapping import nav  # noqa: E402
from art2d.mapping.geometry import Ellipse, Polygon, Rect  # noqa: E402
from art2d.mapping.layout import validate_layout  # noqa: E402
from art2d.matte.key import matte  # noqa: E402
from art2d.motion.loop import gait_loop  # noqa: E402
from art2d.pixelgrid.snap import merge_palette, snap  # noqa: E402
from art2d.sheet.locality import edit_locality  # noqa: E402
from art2d.sheet.qc import frame_checks, split_sheet  # noqa: E402
from art2d.sheet.team import team_mask  # noqa: E402

FORBIDDEN = frozenset({"media_router", "urllib", "urllib3", "http", "socket", "socketserver", "requests", "httpx",
                       "ssl", "ftplib", "aiohttp", "smtplib", "telnetlib", "xmlrpc", "websocket", "websockets",
                       "asyncio", "subprocess", "ctypes", "multiprocessing"})
KEYS = {"magenta": (255, 0, 255), "green": (0, 255, 0), "blue": (0, 0, 255)}

# the sole the gait uses: anchor y, less half the limb width and the outline
STAND = {"leg-far": {"foot": [15, 29]}, "leg-near": {"foot": [17, 29]}}
HERO = {
    "schema": "art2d.pixelspec.v1", "name": "hero", "canvas": [32, 32], "anchor": [16, 31],
    "palette": {"k": "#1a1c2c", "s": "#f2c8a0", "h": "#7a3b2e", "t": "#3b5dc9", "T": "#29366f", "l": "#5d6b8a",
                "L": "#3a4460", "w": "#f4f4f4", "o": "#ffcd75"},
    "variants": {"red": {"t": "#b13e53", "T": "#5d275d"}},
    "outline": {"fill": "k"},
    "layers": [
        {"name": "torso", "z": 2, "shapes": [{"kind": "rect", "box": [13, 13, 6, 5], "fill": "t"},
                                             {"kind": "rect", "box": [13, 18, 6, 3], "fill": "T"}]},
        {"name": "head", "z": 3, "origin": [12, 4],
         "rows": [".hhhhhh.", "hhhhhhhh", "hhhhssss", "hhsssksk", "hhssssss", ".hssssss", "..sssss."]}],
    "limbs": [
        {"name": "leg-far", "z": 0, "root": [15, 20], "lengths": [5, 5.5], "fill": "L", "phase": 0.5},
        {"name": "leg-near", "z": 1, "root": [17, 20], "lengths": [5, 5.5], "fill": "l"},
        {"name": "arm", "z": 4, "kind": "arm", "root": [16, 14], "lengths": [4, 3], "fill": "s", "phase": 0.5}],
    "frames": [{"name": "idle", "limbs": STAND}, {"name": "idle-low", "limbs": STAND, "layers": {"head": {"dy": 1}}}],
    "clips": {
        "idle": {"frames": ["idle", "idle-low"], "durationMs": [400, 300], "loop": "pingpong"},
        "walk": {"gait": {"frames": 8, "stride": 9, "lift": 3}, "durationMs": 80, "loop": "cycle",
                 "events": [{"frame": 0, "name": "step"}, {"frame": 4, "name": "step"}]},
        "hit": {"fx": {"kind": "burst", "frames": 5, "radius": 13, "ramp": ["w", "o"]}, "durationMs": 50,
                "loop": "once"}}}

TREE = {"schema": "art2d.pixelspec.v1", "name": "tree", "canvas": [24, 32], "anchor": [12, 31],
        "palette": {"k": "#1a2c1c", "g": "#38b764", "d": "#257179", "b": "#7a4a2e"}, "outline": {"fill": "k"},
        "layers": [{"name": "trunk", "shapes": [{"kind": "rect", "box": [10, 20, 4, 10], "fill": "b"}]},
                   {"name": "crown", "shapes": [{"kind": "ellipse", "box": [2, 2, 20, 20], "fill": "d"},
                                                {"kind": "ellipse", "box": [4, 2, 14, 13], "fill": "g"}]}]}

MEADOW = {
    "schema": "art2d.autotile.v1", "name": "meadow", "tileSize": 16, "seed": 5, "variants": 2, "edge": "#d8c890",
    "materials": [{"name": "water", "colors": ["#2f6fb0", "#3b7fc4", "#5fa8dc"], "walkable": False},
                  {"name": "grass", "colors": ["#3f8f4a", "#4aa457", "#6cc070"]}],
    "map": {
        "vertices": ["1111111111111", "1111111111111", "1111000111111", "1111000011111", "1111100011111",
                     "1111111111111", "1111111111111", "1111111111111"],
        "actor": {"radius": 5, "ySquash": 0.6},
        "props": {"tree": {"path": "tree.png", "anchor": [12, 31],
                           "footprint": {"shape": "ellipse", "width": 12, "depth": 6, "offset": [0, -2]}},
                  "flower": {"path": "tree.png", "anchor": [12, 31]}},
        "objects": [{"id": "tree-a", "prop": "tree", "x": 40, "y": 60}, {"id": "flower", "prop": "flower", "x": 20, "y": 40},
                    {"id": "tree-b", "prop": "tree", "x": 160, "y": 90, "flipX": True, "scale": 2}],
        "collision": {"rects": [[100, 96, 8, 8]]},
        "spawns": [{"id": "start", "x": 24, "y": 96}], "targets": [{"id": "chest", "x": 170, "y": 20}],
        "portals": [{"id": "east", "to": "cave", "trigger": {"shape": "rect", "x": 186, "y": 40, "w": 6, "h": 24}}]}}


def edited(doc: dict, **changes) -> dict:
    out = json.loads(json.dumps(doc))
    out.update(changes)
    return out


def failed(checks: list[dict]) -> set[str]:
    return {item["id"] for item in checks if item["status"] == "fail"}


def forbidden_imports(source: str) -> list[str]:
    """Forbidden modules a source imports, by statement or by a dynamic import, exec or eval."""
    hits = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "", *(alias.name for alias in node.names)]
        elif isinstance(node, ast.Call):
            called = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if called in ("__import__", "import_module", "exec", "eval") and not (
                    isinstance(node.func, ast.Attribute) and called in ("exec", "eval")):
                hits.append(f"dynamic:{called}")
        hits += [name for name in names if FORBIDDEN & set(name.split("."))]
    return hits


class CliCase(unittest.TestCase):
    """Runs the CLI in-process inside a throwaway folder."""

    def setUp(self) -> None:
        holder = tempfile.TemporaryDirectory(prefix="art2d-")
        self.addCleanup(holder.cleanup)
        self.dir = Path(holder.name)

    def run_cli(self, *args: object) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([str(arg) for arg in args])
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1, "a command prints exactly one JSON line")
        return code, json.loads(lines[0])

    def ok(self, *args: object) -> dict:
        code, line = self.run_cli(*args)
        self.assertEqual(code, 0, line)
        self.assertEqual(line["status"], "pass")
        return line

    def write(self, name: str, doc: dict) -> Path:
        path = self.dir / name
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def image(self, name: str, pixels: np.ndarray) -> Path:
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png_bytes(pixels))
        return path

    def assert_nothing_left(self, out: Path) -> None:
        self.assertFalse(out.exists(), "a failed check must not publish")
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".")], [], "stage folder left behind")

    def draw_world(self) -> None:
        """hero/, tree.png and meadow/ in the working folder."""
        self.ok("draw", "--spec", self.write("hero.json", HERO), "--out", self.dir / "hero")
        self.image("tree.png", pixelspec.render(TREE).frames[0])
        self.ok("draw", "--spec", self.write("meadow.json", MEADOW), "--out", self.dir / "meadow")


class IsolationTests(unittest.TestCase):
    def test_no_network_or_router_import(self) -> None:
        files = sorted(PACKAGE.rglob("*.py"))
        self.assertGreater(len(files), 20)
        for path in files:
            self.assertEqual(forbidden_imports(path.read_text(encoding="utf-8")), [], path.name)

    def test_planted_imports_are_caught(self) -> None:
        for source in ("import socket", "from urllib import request", "import http.client as c",
                       "def f():\n    import requests", "from tools.media_router import class1",
                       "from ..  import media_router", "__import__('ssl')", "import importlib\nimportlib.import_module(x)"):
            self.assertTrue(forbidden_imports(source), source)

    def test_installed_copy_draws_without_opening_a_socket(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(PACKAGE, root / "tools" / "art2d", ignore=shutil.ignore_patterns("__pycache__"))
            (root / "tree.json").write_text(json.dumps(TREE), encoding="utf-8")
            guard = ("import sys, runpy\n"
                     "def hook(event, args):\n"
                     "    if event.startswith(('socket.', 'subprocess.', 'os.system')): raise SystemExit('blocked ' + event)\n"
                     "sys.addaudithook(hook)\n"
                     "sys.argv = sys.argv[1:]\n"
                     "runpy.run_path(sys.argv[0], run_name='__main__')\n")
            (root / "guard.py").write_text(guard, encoding="utf-8")
            done = subprocess.run([sys.executable, "-B", "guard.py", "tools/art2d/cli.py", "draw", "--spec", "tree.json",
                                   "--out", "out"], cwd=root, capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
            self.assertTrue((root / "out" / "atlas.png").is_file())


class CoreTests(CliCase):
    def test_one_oklab_implementation(self) -> None:
        owners = [p.name for p in PACKAGE.rglob("*.py") if "0.4122214708" in p.read_text(encoding="utf-8")]
        self.assertEqual(owners, ["colour.py"])
        np.testing.assert_allclose(colour.to_oklab([255, 255, 255]), [1, 0, 0], atol=1e-3)
        np.testing.assert_allclose(colour.to_oklab([255, 0, 0]), [0.628, 0.225, 0.126], atol=1e-3)

    def test_premultiplied_resampling_has_no_dark_fringe(self) -> None:
        art = np.zeros((16, 16, 4), np.uint8)
        art[4:12, 4:12] = (250, 200, 40, 255)
        out = place(art, 0.4, (0.3, 0.2), (7, 7), "lanczos")
        soft = out[(out[..., 3] > 40) & (out[..., 3] < 250)][:, :3].astype(int)
        self.assertGreater(len(soft), 0)
        self.assertLessEqual(int(np.abs(soft - (250, 200, 40)).max()), 4)

    def test_labels_match_brute_force(self) -> None:
        rng = np.random.default_rng(3)
        for diagonal in (True, False):
            mask = rng.random((23, 31)) < 0.45
            for labels, count in (regions._label_runs(mask, diagonal), regions.label(mask, diagonal)):
                seen = np.zeros(mask.shape, int)
                current = 0
                for start in np.argwhere(mask).tolist():
                    if seen[tuple(start)]:
                        continue
                    current += 1
                    stack = [tuple(start)]
                    seen[tuple(start)] = current
                    while stack:
                        y, x = stack.pop()
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                a, b = y + dy, x + dx
                                if (diagonal or not (dy and dx)) and 0 <= a < 23 and 0 <= b < 31 and mask[a, b] \
                                        and not seen[a, b]:
                                    seen[a, b] = current
                                    stack.append((a, b))
                self.assertEqual(count, current)
                np.testing.assert_array_equal(labels, seen)

    def test_merge_rects_cover_exactly_once(self) -> None:
        mask = np.random.default_rng(1).random((20, 30)) < 0.6
        cover = np.zeros(mask.shape, int)
        for x, y, w, h in regions.merge_rects(mask):
            cover[y:y + h, x:x + w] += 1
        np.testing.assert_array_equal(cover, mask.astype(int))

    def test_schemas_are_supported_and_present(self) -> None:
        for name in ("job.v1", "master.v1", "registration.v1", "animation.v3", "sheet_qc.v1", "edit_locality.v1",
                     "map_bundle.v2", "nav_grid.v1"):
            self.assertEqual(schema.load_schema(name)["$id"], name)
        with self.assertRaisesRegex(InputError, "unknown field 'extra'"):
            schema.validate(edited(TREE, extra=1), "pixelspec.v1")
        with self.assertRaisesRegex(InputError, r"canvas\[0\]"):
            schema.validate(edited(TREE, canvas=[True, 4]), "pixelspec.v1")

    def test_publish_refuses_then_forces_only_its_own_folder(self) -> None:
        spec, out = self.write("tree.json", TREE), self.dir / "out"
        self.ok("draw", "--spec", spec, "--out", out)
        before = (out / "atlas.png").read_bytes()
        code, line = self.run_cli("draw", "--spec", spec, "--out", out)
        self.assertEqual((code, line["status"]), (1, "error"))
        (out / "atlas.png.import").write_text("engine sidecar", encoding="utf-8")
        recoloured = edited(TREE, palette={**TREE["palette"], "g": "#ff0000"})
        self.ok("draw", "--spec", self.write("red.json", recoloured), "--out", out, "--force")
        self.assertNotEqual((out / "atlas.png").read_bytes(), before)
        self.assertEqual((out / "atlas.png.import").read_text(encoding="utf-8"), "engine sidecar")
        foreign = self.dir / "mine"
        foreign.mkdir()
        (foreign / "notes.txt").write_text("keep", encoding="utf-8")
        code, _ = self.run_cli("draw", "--spec", spec, "--out", foreign, "--force")
        self.assertEqual(code, 1)
        self.assertEqual((foreign / "notes.txt").read_text(encoding="utf-8"), "keep")

    def test_failed_check_leaves_a_forced_destination_untouched(self) -> None:
        out = self.dir / "out"
        self.ok("draw", "--spec", self.write("tree.json", TREE), "--out", out)
        state = {p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()}
        blank = self.image("blank.png", np.full((8, 8, 4), 255, np.uint8))
        code, line = self.run_cli("team-mask", "--input", blank, "--accent", "#ff0000", "--out", out, "--force")
        self.assertEqual((code, line["failed"][0]["id"]), (4, "accent-found"))
        self.assertEqual({p.name: p.read_bytes() for p in out.rglob("*") if p.is_file()}, state)

    def test_paths_and_json_are_strict(self) -> None:
        self.draw_world()
        animation = self.dir / "hero" / "animation.json"
        doc = json.loads(animation.read_text(encoding="utf-8"))
        for path in ("../hero/atlas.png", "/etc/hostname", "a\\b.png"):
            animation.write_text(json.dumps(edited(doc, atlas={**doc["atlas"], "path": path})), encoding="utf-8")
            code, line = self.run_cli("export", "web", "--animation", animation, "--out", self.dir / "web")
            self.assertEqual(code, 1)
            self.assertIn("relative path", line["error"])
        (self.dir / "dup.json").write_text('{"schema": "a", "schema": "b"}', encoding="utf-8")
        self.assertIn("duplicate key", self.run_cli("draw", "--spec", self.dir / "dup.json", "--out", self.dir / "x")[1]["error"])


class CodeArtTests(CliCase):
    def test_rows_draw_exact_pixels(self) -> None:
        spec = {"schema": "art2d.pixelspec.v1", "name": "gem", "canvas": [4, 3],
                "palette": {"a": "#d04040", "h": "#ffb0a0"}, "layers": [{"name": "b", "origin": [1, 0], "rows": [".a", "ah"]}]}
        frame = pixelspec.render(spec).frames[0]
        want = np.zeros((3, 4, 4), np.uint8)
        want[0, 2] = want[1, 1] = (0xD0, 0x40, 0x40, 255)
        want[1, 2] = (0xFF, 0xB0, 0xA0, 255)
        np.testing.assert_array_equal(frame, want)

    def test_hero_is_palette_exact_deterministic_and_recolours_only(self) -> None:
        first, again, red = pixelspec.render(HERO), pixelspec.render(HERO), pixelspec.render(HERO, "red")
        np.testing.assert_array_equal(first.frames, again.frames)
        np.testing.assert_array_equal(first.frames[..., 3], red.frames[..., 3])
        self.assertTrue((first.frames != red.frames).any())
        used = {tuple(c) for c in first.frames[first.frames[..., 3] > 0][:, :3].tolist()}
        self.assertLessEqual(used, {colour.parse_hex(c) for c in HERO["palette"].values()})
        self.assertEqual(set(np.unique(first.frames[..., 3])), {0, 255})

    def test_planted_foot_stays_on_the_ground(self) -> None:
        drawing = pixelspec.render(HERO)
        for index in drawing.clips["idle"].frames + drawing.clips["walk"].frames:
            self.assertEqual(regions.bbox(drawing.frames[index][..., 3] > 0)[3], 31)

    def test_bad_specs_are_refused(self) -> None:
        off = edited(TREE, layers=[{"name": "a", "origin": [23, 0], "rows": ["gg"]}])
        for spec, message in ((off, "leaves the"), (edited(TREE, palette={"g": "#38b764"}), "not in the palette"),
                              (edited(HERO, clips={"../x": {"frames": ["idle"], "durationMs": 9}}), "clip name"),
                              (edited(HERO, clips={"a": {"frames": ["idle"], "durationMs": [9, 9]}}), "2 durations")):
            with self.assertRaisesRegex(InputError, message):
                pixelspec.render(spec)

    def test_autotile_joins_are_proven_and_a_detuned_set_fails(self) -> None:
        rule = autotile.Tileset(MEADOW)
        tiles = rule.tiles()
        self.assertEqual(autotile.prove(rule, tiles, 5)["mismatches"], 0)
        damaged = tiles.copy()
        damaged[6, 0, 3] ^= 1
        self.assertGreater(autotile.prove(rule, damaged, 5)["mismatches"], 0)
        detuned = autotile.Tileset(MEADOW, detune=True)
        self.assertGreater(autotile.prove(detuned, detuned.tiles(), 5)["mismatches"], 0)

    def test_svg_is_optional_and_self_contained(self) -> None:
        spec = self.dir / "a.svg"
        good = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="4" height="8" fill="#ff0000"/></svg>'
        spec.write_text(good.replace("<rect", '<image href="file:///etc/passwd"/><rect'), encoding="utf-8")
        code, line = self.run_cli("draw", "--spec", spec, "--out", self.dir / "o", "--width", 16)
        self.assertEqual(code, 1)
        self.assertIn("self-contained", line["error"])
        spec.write_text(good, encoding="utf-8")
        code, line = self.run_cli("draw", "--spec", spec, "--out", self.dir / "o", "--width", 16)
        try:
            import resvg_py  # noqa: F401
        except ImportError:
            self.assertEqual(code, 1)
            self.assertIn("resvg-py", line["error"])
        else:
            self.assertEqual(code, 0, line)
            pixels = load_rgba(self.dir / "o" / "sprite.png")
            self.assertEqual(pixels.shape, (16, 16, 4))
            self.assertEqual(pixels[8, 2].tolist(), [255, 0, 0, 255])
            self.assertEqual(pixels[8, 14, 3], 0)


def on_key(art: np.ndarray, key: tuple[int, int, int]) -> np.ndarray:
    alpha = art[..., 3:] / 255.0
    rgb = np.round(art[..., :3] * alpha + np.array(key) * (1 - alpha)).astype(np.uint8)
    return np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)])


class MatteTests(CliCase):
    def test_nearest_pixel_art_keys_exactly_on_every_key(self) -> None:
        """Upstream raised ValueError here for green and blue."""
        idle = pixelspec.render(HERO).frames[0]
        for name, key in KEYS.items():
            with self.subTest(key=name):
                out, checks, info = matte(on_key(idle, key), sampling="nearest")
                self.assertEqual((failed(checks), info["quality"]), (set(), "hard"))
                np.testing.assert_array_equal(out, idle)

    def test_soft_edges_recover_alpha_and_colour(self) -> None:
        ys, xs = (np.mgrid[0:768, 0:768] + 0.5) / 8
        disc = ((xs - 48) ** 2 + (ys - 48) ** 2 < 900) & ((xs - 48) ** 2 + (ys - 48) ** 2 > 100)
        truth = disc.reshape(96, 8, 96, 8).mean((1, 3))
        colour_of = np.zeros((96, 96, 3))
        colour_of[:, :48], colour_of[:, 48:] = (230, 120, 40), (40, 60, 90)
        for name, key in KEYS.items():
            with self.subTest(key=name):
                mixed = np.round(truth[..., None] * colour_of + (1 - truth[..., None]) * np.array(key)).astype(np.uint8)
                out, checks, _ = matte(np.dstack([mixed, np.full((96, 96), 255, np.uint8)]))
                self.assertEqual(failed(checks), set())
                self.assertLess(np.abs(out[..., 3] / 255 - truth)[(truth > 0) & (truth < 1)].mean(), 0.03)
                clear = (truth > 0.3) & (out[..., 3] > 76)
                # navy on the blue key keeps its blue: despill compares with the clean interior nearby
                self.assertLess(np.abs(out[..., :3].astype(float) - colour_of)[clear].mean(), 1.5)

    def test_protected_and_enclosed_key_colours_stay(self) -> None:
        art = np.zeros((24, 24, 4), np.uint8)
        art[4:20, 4:20] = (40, 40, 60, 255)
        shot = on_key(art, KEYS["green"])
        shot[10:12, 10:12, :3] = (0, 255, 0)
        self.assertEqual(matte(shot, sampling="nearest")[0][10, 10, 3], 0)
        self.assertEqual(matte(shot, sampling="nearest", keep_enclosed=True)[0][10, 10, 3], 255)
        shot[10:12, 10:12, :3] = (0, 230, 40)
        self.assertEqual(matte(shot, sampling="nearest", protect=["#00e628"])[0][10, 10, 3], 255)

    def test_no_key_backdrop_is_an_error(self) -> None:
        plain = self.image("grey.png", np.full((32, 32, 4), 255, np.uint8) // 2 + 128)
        code, line = self.run_cli("matte", "--input", plain, "--out", self.dir / "o")
        self.assertEqual(code, 1)
        self.assertIn("border", line["error"])


class PixelGridTests(CliCase):
    def setUp(self) -> None:
        super().setUp()
        self.truth = pixelspec.render(HERO).frames[0][4:31, 11:21]
        x0, y0, x1, y1 = regions.bbox(self.truth[..., 3] > 0)
        self.truth = self.truth[y0:y1, x0:x1]

    def enlarged(self, cell: float, noise: float = 0.0) -> np.ndarray:
        h, w = self.truth.shape[:2]
        ys, xs = np.mgrid[0:int(h * cell) + 12, 0:int(w * cell) + 14] + 0.5
        row, col = np.floor((ys - 5) / cell).astype(int), np.floor((xs - 7) / cell).astype(int)
        inside = (row >= 0) & (col >= 0) & (row < h) & (col < w)
        art = np.where(inside[..., None], self.truth[row.clip(0, h - 1), col.clip(0, w - 1)], 0).astype(np.uint8)
        shot = on_key(art, KEYS["green"]).astype(float)
        shot[..., :3] += np.random.default_rng(0).normal(0, noise, shot[..., :3].shape)
        return np.clip(np.round(shot), 0, 255).astype(np.uint8)

    def test_whole_fractional_and_noisy_grids_snap_back(self) -> None:
        for cell, noise in ((4, 0), (8, 4), (10.7, 4)):
            with self.subTest(cell=cell, noise=noise):
                sprite, checks, _ = snap(self.enlarged(cell, noise))
                self.assertEqual(failed(checks), set())
                self.assertEqual(sprite.shape, self.truth.shape)
                np.testing.assert_array_equal(sprite[..., 3], self.truth[..., 3])
                self.assertLessEqual(np.abs(sprite.astype(int) - self.truth).max(), 6)

    def test_gridless_gradient_and_noise_exit_4(self) -> None:
        ys, xs = np.mgrid[0:200, 0:200]
        body = (xs >= 24) & (xs < 176) & (ys >= 24) & (ys < 176)
        noise = np.random.default_rng(2).integers(0, 255, (200, 200, 3))
        pictures = {"steep": np.dstack([xs, 200 - ys, 90 + 0 * xs]), "slow": np.dstack([xs // 4 + 60, ys // 4 + 40, 90 + 0 * xs]),
                    "noise": noise}
        for name, picture in pictures.items():
            shot = np.full((200, 200, 4), 255, np.uint8)
            shot[..., :3] = np.where(body[..., None], picture, KEYS["magenta"])
            for extra in ((), ("--cell", 4), ("--cell", 8)):
                with self.subTest(picture=name, extra=extra):
                    out = self.dir / "o"
                    code, line = self.run_cli("snap", "--input", self.image("in.png", shot), "--out", out, *extra)
                    self.assertEqual((code, line["failed"][0]["id"]), (4, "pixel-grid"))
                    self.assert_nothing_left(out)

    def test_dirty_cells_fail_the_purity_gate(self) -> None:
        shot = self.enlarged(12)
        rng = np.random.default_rng(4)
        figure = (shot[..., :3] != KEYS["green"]).any(-1)
        speck = figure & (rng.random(figure.shape) < 0.3)
        shot[speck, :3] = np.clip(shot[speck, :3].astype(int) + 40, 0, 255)
        code, line = self.run_cli("snap", "--input", self.image("in.png", shot), "--cell", 12, "--min-grid", 0,
                                  "--out", self.dir / "o")
        self.assertEqual((code, [item["id"] for item in line["failed"]]), (4, ["cell-purity"]))
        self.assert_nothing_left(self.dir / "o")

    def test_interior_key_colour_does_not_become_a_hole(self) -> None:
        self.truth = self.truth.copy()
        self.truth[14, 4] = (0, 255, 0, 255)
        sprite, checks, _ = snap(self.enlarged(8))
        self.assertEqual(failed(checks), set())
        self.assertEqual(sprite[14, 4].tolist(), [0, 255, 0, 255])

    def test_rare_colour_survives_the_merge_and_a_far_lock_fails(self) -> None:
        common = np.array([[60 + i, 90, 120] for i in range(12)] * 50 + [[200, 200, 210]] * 80, np.uint8)
        merged = merge_palette(np.vstack([common, [[230, 30, 30]]]), 3).tolist()
        self.assertEqual(len(merged), 3)
        self.assertIn([230, 30, 30], merged)
        near = np.unique(self.truth[self.truth[..., 3] > 0][:, :3], axis=0)
        self.assertEqual(failed(snap(self.enlarged(8), palette=near)[1]), set())
        self.assertEqual(failed(snap(self.enlarged(8), palette=np.array([[0, 255, 255]]))[1]), {"palette-lock-shift"})


class SheetTests(CliCase):
    def setUp(self) -> None:
        super().setUp()
        drawing = pixelspec.render(HERO)
        self.walk = drawing.frames[drawing.clips["walk"].frames]
        self.sheet = np.concatenate([np.concatenate(list(self.walk[row * 4:row * 4 + 4]), 1) for row in (0, 1)])

    def test_clean_sheet_passes_and_is_sliced(self) -> None:
        out = self.dir / "qc"
        self.ok("qc", "--sheet", self.image("sheet.png", self.sheet), "--grid", "4,2", "--cycle", "--out", out)
        np.testing.assert_array_equal(load_rgba(out / "frames" / "005.png"), self.walk[5])
        self.assertEqual(json.loads((out / "sheet-qc.json").read_text())["frames"], 8)

    def test_planted_sheet_defects(self) -> None:
        spill = self.sheet.copy()
        spill[12:16, 20:40] = (200, 0, 0, 255)
        self.assertIn("cell-spill", failed(split_sheet(spill, 2, 4)[1]))
        cut = self.sheet.copy()
        cut[0, 5] = (200, 0, 0, 255)
        self.assertEqual(failed(split_sheet(cut, 2, 4)[1]), {"sheet-edge"})
        empty = self.sheet.copy()
        empty[:32, :32] = 0
        self.assertEqual(failed(split_sheet(empty, 2, 4)[1]), {"empty-cells"})
        code, _ = self.run_cli("qc", "--sheet", self.image("bad.png", spill), "--grid", "4,2", "--out", self.dir / "qc")
        self.assertEqual(code, 4)
        self.assert_nothing_left(self.dir / "qc")

    def test_planted_frame_defects(self) -> None:
        self.assertEqual(failed(frame_checks(self.walk, cycle=True)[0]), set())
        twin = self.walk.copy()
        twin[3] = twin[2]
        self.assertEqual(failed(frame_checks(twin)[0]), {"near-duplicates"})
        big = self.walk.copy()
        big[2, 4:10, 6:27] = (120, 60, 40, 255)
        self.assertEqual(failed(frame_checks(big)[0]), {"head-ratio"})
        jump = np.stack([np.roll(self.walk[0], shift, 1) for shift in (0, 1, 2, 3, 4, 5, 6)])
        self.assertIn("loop-join", failed(frame_checks(jump, cycle=True)[0]))

    def test_locality_catches_opaque_black_against_transparent(self) -> None:
        """Upstream compared premultiplied colour, where both are (0, 0, 0)."""
        before = self.walk[0]
        for name, swap in (("to-black", (0, 0, 0, 255)), ("to-clear", (0, 0, 0, 0))):
            source, after = before.copy(), before.copy()
            source[2:5, 2:5] = (0, 0, 0, 255 - swap[3])
            after[2:5, 2:5] = swap
            paths = self.image("before.png", source), self.image("after.png", after)
            for mode in ((), ("--exact",)):
                with self.subTest(swap=name, mode=mode):
                    out = self.dir / "loc"
                    code, line = self.run_cli("locality", "--before", paths[0], "--after", paths[1],
                                              "--protect-box", "0,0,8,8", "--out", out, *mode)
                    self.assertEqual((code, line["failed"][0]["id"]), (4, "protected-unchanged"))
                    self.assert_nothing_left(out)

    def test_locality_allows_the_edit_box_only(self) -> None:
        after = self.walk[0].copy()
        after[4:10, 12:20] = (10, 200, 60, 255)
        self.assertEqual(failed(edit_locality(self.walk[0], after, edit=[(12, 4, 20, 10)], exact=True)[0]), set())
        self.assertEqual(failed(edit_locality(self.walk[0], after, edit=[(12, 4, 19, 10)], exact=True)[0]),
                         {"outside-edit-unchanged"})
        self.assertEqual(failed(edit_locality(after, after, edit=[(12, 4, 20, 10)])[0]), {"edit-is-visible"})

    def test_team_mask_takes_every_shade_of_the_accent_only(self) -> None:
        art = np.zeros((4, 4, 4), np.uint8)
        art[0], art[1], art[2] = (59, 93, 201, 255), (30, 47, 100, 255), (242, 200, 160, 255)
        base, mask, checks, _ = team_mask(art, "#3b5dc9")
        self.assertEqual(failed(checks), set())
        self.assertEqual(mask[:, 0].tolist(), [255, 255, 0, 0])
        self.assertEqual(base[0, 0].tolist(), [255, 255, 255, 255])
        self.assertTrue(base[1, 0, 0] == base[1, 0, 1] == base[1, 0, 2] < 160)
        np.testing.assert_array_equal(base[2:], art[2:])
        self.assertEqual(failed(team_mask(art, "#20c040")[2]), {"accent-found"})


class MotionTests(CliCase):
    def setUp(self) -> None:
        super().setUp()
        drawing = pixelspec.render(HERO)
        self.walk = drawing.frames[drawing.clips["walk"].frames]
        self.image("master.png", drawing.frames[0])
        self.job = self.dir / "job" / "job.json"
        self.ok("register", "prepare", "--master", self.dir / "master.png", "--name", "hero", "--canvas", "128,160",
                "--anchor", "16,31", "--sampling", "nearest", "--out", self.job.parent)

    def clip(self, frames: np.ndarray, name: str = "clip", lift: int = 0) -> Path:
        """Frames as a clip maker would return them on the reference canvas; frame i raised by i * lift."""
        reference = json.loads(self.job.read_text())["reference"]
        ox, oy = reference["offset"]
        for index, frame in enumerate(frames):
            made = place(frame, reference["scale"], (ox, oy - index * lift * reference["scale"]), (128, 160), "nearest")
            self.image(f"{name}/{index:02d}.png", made)
        return self.dir / name

    def test_every_frame_uses_the_one_pinned_transform(self) -> None:
        out = self.dir / "out"
        self.ok("register", "apply", "--job", self.job, "--frames", self.clip(self.walk), "--out", out)
        for index, frame in enumerate(self.walk):
            np.testing.assert_array_equal(load_rgba(out / "frames" / f"{index:03d}.png"), frame)
        doc = json.loads((out / "registration.json").read_text())
        self.assertEqual(doc["masterSha256"], sha256_bytes((self.job.parent / "master.json").read_bytes()))

    def test_a_changed_master_is_refused(self) -> None:
        master = self.job.parent / "master.png"
        master.write_bytes(png_bytes(self.walk[1]))
        code, line = self.run_cli("register", "apply", "--job", self.job, "--frames", self.clip(self.walk),
                                  "--out", self.dir / "out")
        self.assertEqual(code, 1)
        self.assertIn("pinned", line["error"])

    def test_feet_lock_steadies_jitter_but_refuses_a_jump(self) -> None:
        still = np.stack([self.walk[0]] * 3)
        clip = self.clip(still, "jitter", lift=1)
        self.ok("register", "apply", "--job", self.job, "--frames", clip, "--lock", "feet", "--out", self.dir / "a")
        for index in range(3):
            np.testing.assert_array_equal(load_rgba(self.dir / "a" / "frames" / f"{index:03d}.png"), still[0])
        jump = self.clip(still, "jump", lift=3)
        self.ok("register", "apply", "--job", self.job, "--frames", jump, "--pad", "0,8,0,0", "--out", self.dir / "b")
        code, line = self.run_cli("register", "apply", "--job", self.job, "--frames", jump, "--lock", "feet",
                                  "--out", self.dir / "c")
        self.assertEqual((code, [item["id"] for item in line["failed"]]), (4, ["feet-lock-is-not-a-jump"]))

    def test_gait_loop_finds_the_stride_not_the_step(self) -> None:
        picked, checks, found = gait_loop(np.concatenate([self.walk] * 3)[3:])
        self.assertEqual((failed(checks), len(picked)), (set(), 8))
        self.assertAlmostEqual(found["period"], 8, delta=0.1)

    def test_no_repeat_exits_4(self) -> None:
        slide = np.stack([np.roll(self.walk[0], x, 1) for x in range(-8, 9)])
        for index, frame in enumerate(slide):
            self.image(f"slide/{index:02d}.png", frame)
        code, line = self.run_cli("loop", "--frames", self.dir / "slide", "--name", "x", "--out", self.dir / "o")
        self.assertEqual((code, line["failed"][0]["id"]), (4, "repeats"))
        self.assert_nothing_left(self.dir / "o")
        self.ok("loop", "--frames", self.dir / "slide", "--name", "x", "--whole", "once", "--out", self.dir / "o")


class MapTests(CliCase):
    def setUp(self) -> None:
        super().setUp()
        self.draw_world()
        self.bundle = self.dir / "meadow" / "map.json"

    def nav(self, **changes) -> tuple[int, dict]:
        """map nav on the meadow with other top-level fields."""
        doc = edited(json.loads(self.bundle.read_text(encoding="utf-8")), **changes)
        path = self.bundle.parent / "changed.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        return self.run_cli("map", "nav", "--bundle", path, "--out", self.dir / "nav", "--force")

    def test_reachable_map_passes_and_a_one_pixel_wall_blocks_it(self) -> None:
        self.assertEqual(self.nav()[0], 0)
        grid = json.loads((self.dir / "nav" / "nav-grid.json").read_text())
        self.assertTrue(all(item["reachable"] for item in grid["targets"]))
        shutil.rmtree(self.dir / "nav")
        code, line = self.nav(collision={"rects": [[139.4, 0, 0.2, 112]]})
        self.assertEqual((code, line["failed"][0]["id"]), (4, "all-reachable"))
        self.assertEqual(len(line["failed"][0]["value"]), 2, "chest and east are both cut off")
        self.assert_nothing_left(self.dir / "nav")
        # the same wall with a gap the actor fits through is fine
        self.assertEqual(self.nav(collision={"rects": [[139.4, 0, 0.2, 90]]})[0], 0)

    def test_spawn_in_water_is_reported(self) -> None:
        code, line = self.nav(spawns=[{"id": "start", "x": 88, "y": 48}])
        self.assertEqual(code, 4)
        self.assertIn("spawn start: the actor does not fit here", line["failed"][0]["value"])

    def test_one_way_and_blocking_materials(self) -> None:
        image = np.zeros((112, 192, 4), np.uint8)
        image[56:58] = (255, 0, 0, 255)

        def reach(kind: str, start_y: float, goal_y: float) -> int:
            data = png_bytes(image)
            (self.bundle.parent / "mat.png").write_bytes(data)
            block = {"path": "mat.png", "sha256": sha256_bytes(data), "materials": {"m": {"color": "#ff0000", "class": kind}}}
            return self.nav(layers=[], objects=[], collision={}, portals=[], materialMap=block,
                            spawns=[{"id": "s", "x": 96, "y": start_y}], targets=[{"id": "t", "x": 96, "y": goal_y}])[0]

        self.assertEqual((reach("one_way", 20, 90), reach("one_way", 90, 20)), (4, 0))
        self.assertEqual((reach("solid", 90, 20), reach("decor", 20, 90)), (4, 0))

    def test_grid_shortcut_equals_the_exact_rule(self) -> None:
        """build_grid only tests suspicious moves exactly; every move must still match clear()."""
        rng = np.random.default_rng(8)
        materials = (rng.random((30, 40)) < 0.02).astype(np.uint8) * rng.integers(1, 3, (30, 40), np.uint8)
        solids = [Rect(20.3, 0, 0.2, 30), Rect(50, 20, 8, 0.3), Ellipse(60, 40, 7, 0.2, 30),
                  Polygon([(5, 50), (30, 45), (30, 45.2)]), Ellipse(35, 15, 4, 4)]
        walk = [Polygon([(1, 1), (79, 2), (78, 59), (40, 52), (2, 58)], [[(8, 20), (12, 20), (10, 26)]], closed=False)]
        for radius, areas, codes in ((3, [], None), (3, walk, None), (2.2, [], materials), (1, walk, materials)):
            model = nav.Collision((80, 60), radius, 0.6, solids, areas, codes, 2)
            grid = nav.build_grid(model)
            rows, cols = grid.valid.shape
            self.assertTrue(grid.valid.any() and not grid.valid.all())
            for r in range(rows):
                for c in range(cols):
                    here = grid.point((r, c))
                    self.assertEqual(bool(grid.valid[r, c]), model.valid(here))
                    for bit, a, b in ((nav.E, r, c + 1), (nav.S, r + 1, c), (nav.W, r, c - 1), (nav.N, r - 1, c)):
                        if grid.valid[r, c] and a in range(rows) and b in range(cols):
                            self.assertEqual(bool(grid.moves[r, c] & bit), model.clear(here, grid.point((a, b))),
                                             (radius, r, c, bit))

    def test_bundle_cross_checks(self) -> None:
        doc = json.loads(self.bundle.read_text(encoding="utf-8"))
        wrong_tile = edited(doc["layers"][0])
        wrong_tile["rows"][0][0] = 999
        for changes, message in (({"layers": [wrong_tile]}, "tiles the tileset lacks"),
                                 ({"objects": [{"id": "a", "prop": "rock", "x": 1, "y": 1}]}, "unknown prop"),
                                 ({"spawns": doc["spawns"] * 2}, "not unique")):
            code, line = self.nav(**changes)
            self.assertEqual(code, 1)
            self.assertIn(message, line["error"])

    def test_side_view_layout(self) -> None:
        level = {"schema": "art2d.layout.v1", "name": "l", "width": 300,
                 "physics": {"jumpHeight": 48, "jumpDistance": 96, "stepUp": 8},
                 "spans": [{"x0": 0, "x1": 100, "kind": "ground", "y": 200}, {"x0": 100, "x1": 180, "kind": "gap"},
                           {"x0": 180, "x1": 300, "kind": "ground", "y": 190}],
                 "spawns": [{"id": "s", "x": 10, "y": 200}], "exits": [{"id": "e", "x": 290, "y": 190}]}
        self.ok("map", "layout", "--layout", self.write("l.json", level), "--out", self.dir / "layout")
        wide = edited(level)
        wide["spans"][1]["x1"] = wide["spans"][2]["x0"] = 197
        self.assertEqual(failed(validate_layout(wide)[0]), {"exits-reachable", "surfaces-reachable"})
        high = edited(level)
        high["spans"][2]["y"] = high["exits"][0]["y"] = 150
        self.assertIn("exits-reachable", failed(validate_layout(high)[0]))
        hole = edited(level)
        hole["spans"][1]["x1"] = 170
        self.assertEqual(failed(validate_layout(hole)[0]), {"spans-are-contiguous"})


class WebExportTests(CliCase):
    def test_canvas_rects_and_three_uvs_address_the_same_pixels(self) -> None:
        self.draw_world()
        self.ok("export", "web", "--animation", self.dir / "hero" / "animation.json", "--out", self.dir / "web")
        canvas, three = (json.loads((self.dir / "web" / f"hero.{kind}.json").read_text()) for kind in ("canvas", "three"))
        atlas = load_rgba(self.dir / "web" / canvas["image"])
        frames = pixelspec.render(HERO).frames
        width, height = three["imageSize"]
        for index, (a, b) in enumerate(zip(canvas["frames"], three["frames"])):
            np.testing.assert_array_equal(atlas[a["y"]:a["y"] + a["h"], a["x"]:a["x"] + a["w"]], frames[index])
            self.assertAlmostEqual(b["offset"][0] * width, a["x"])
            self.assertAlmostEqual((1 - b["offset"][1] - b["repeat"][1]) * height, a["y"])
        self.assertFalse(canvas["imageSmoothingEnabled"])
        self.assertEqual(three["texture"]["magFilter"], "NearestFilter")
        self.assertEqual(canvas["clips"]["walk"]["events"][1], {"frame": 4, "name": "step"})


GODOT = shutil.which("godot") or shutil.which("godot4")
GODOT_CHECK = r'''extends SceneTree

var errors: PackedStringArray = []

func want(label: String, got: Variant, expected: Variant) -> void:
	if str(got) != str(expected):
		errors.append("%s: got %s, expected %s" % [label, got, expected])

func bodies(world: World2D, at: Vector2) -> Array:
	var query := PhysicsPointQueryParameters2D.new()
	query.position = at
	var names: Array = world.direct_space_state.intersect_point(query).map(func(hit: Dictionary) -> String: return str(hit.collider.name))
	names.sort()
	return names

func _initialize() -> void:
	await check()
	for line: String in errors:
		print("ASSERT ", line)
	print("ART2D_CHECK ", "FAIL" if errors else "OK")
	quit(1 if errors else 0)

func check() -> void:
	var expected: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://expected.json"))
	var frames := load("res://art/hero.frames.tres") as SpriteFrames
	if frames == null:
		errors.append("SpriteFrames did not load")
		return
	for clip: String in expected.clips:
		var spec: Dictionary = expected.clips[clip]
		if not frames.has_animation(clip):
			errors.append("clip %s is missing" % clip)
			continue
		want(clip + " frames", frames.get_frame_count(clip), int(spec.ms.size()))
		want(clip + " loop", frames.get_animation_loop_mode(clip), int(spec.loop))
		for i: int in mini(frames.get_frame_count(clip), spec.ms.size()):
			want("%s ms %d" % [clip, i], roundi(1000.0 * frames.get_frame_duration(clip, i) / frames.get_animation_speed(clip)), int(spec.ms[i]))
			var texture := frames.get_frame_texture(clip, i)
			want("%s size %d" % [clip, i], texture.get_size() if texture else null, Vector2(32, 32))
	var hero := (load("res://art/hero.tscn") as PackedScene).instantiate() as AnimatedSprite2D
	root.add_child(hero)
	want("hero filter", hero.texture_filter, CanvasItem.TEXTURE_FILTER_NEAREST)
	want("hero offset", hero.offset, Vector2(-16, -31))
	await process_frame  # autoplay starts here
	want("autoplay", hero.animation, "idle")
	hero.play(&"walk")
	var seen := {}
	for i in 60:
		seen[hero.frame] = true
		await process_frame
	want("walk frames shown", seen.size(), 8)
	var finished := [false]
	hero.animation_finished.connect(func() -> void: finished[0] = true)
	hero.play(&"hit")
	for i in 30:
		await process_frame
	want("one-shot finishes", finished[0], true)

	var packed := load("res://art/meadow.tscn") as PackedScene
	if packed == null:
		errors.append("map scene did not load")
		return
	var map := packed.instantiate() as Node2D
	root.add_child(map)
	want("map filter", map.texture_filter, CanvasItem.TEXTURE_FILTER_NEAREST)
	var layer := map.get_node("Layer_ground") as TileMapLayer
	want("cells", layer.get_used_cells().size(), int(expected.cells))
	want("grass is walkable", layer.get_cell_tile_data(Vector2i(0, 0)).get_custom_data("walkable"), true)
	want("water is not walkable", layer.get_cell_tile_data(Vector2i(4, 2)).get_custom_data("walkable"), false)
	want("navigation layers", layer.tile_set.get_navigation_layers_count(), 1)
	want("grass has navigation", layer.get_cell_tile_data(Vector2i(0, 0)).get_navigation_polygon(0) != null, true)
	want("water has no navigation", layer.get_cell_tile_data(Vector2i(4, 2)).get_navigation_polygon(0) == null, true)
	want("terrain", layer.tile_set.get_terrain_name(0, 1), "grass")
	for i in 3:
		await physics_frame
	var world := map.get_world_2d()
	for at: Array in [[-5, 50], [197, 50], [100, -5], [100, 117]]:
		want("world bounds at %s" % [at], bodies(world, Vector2(at[0], at[1])), ["WorldBounds"])
	want("open ground", bodies(world, Vector2(24, 96)), [])
	want("water collides", bodies(world, Vector2(72, 40)), ["Layer_ground"])
	want("solid rect", bodies(world, Vector2(104, 100)), ["Solids"])
	want("tree-a body", bodies(world, Vector2(40, 58)), ["tree-a"])
	want("tree-b body, scaled", bodies(world, Vector2(150, 86)), ["tree-b"])
	want("flower does not collide", map.get_node("Props/flower") is StaticBody2D, false)
	want("tree sprite mirrored", (map.get_node("Props/tree-b/Sprite") as Sprite2D).flip_h, true)
	want("spawn", (map.get_node("Spawns/start") as Node2D).position, Vector2(24, 96))
	want("portal target", map.get_node("Portals/east").get_meta("to"), "cave")
	var path := PackedVector2Array()
	for i in 120:
		path = NavigationServer2D.map_get_path(world.navigation_map, Vector2(24, 30), Vector2(170, 40), true)
		if not path.is_empty():
			break
		await physics_frame
	want("navigation path arrives", path[-1] if path else null, Vector2(170, 40))
	for i in maxi(0, path.size() - 1):
		if Geometry2D.segment_intersects_segment(path[i], path[i + 1], Vector2(72, 34), Vector2(72, 46)) != null:
			errors.append("navigation path crosses water")
'''
ENGINE_ERROR = re.compile(r"SCRIPT ERROR|Parse Error|Failed loading|ERROR: (?!.*(?:leaked|still in use))")


@unittest.skipUnless(GODOT, "SKIPPED: no Godot binary; the exported resources were not verified")
class GodotRoundTripTests(CliCase):
    """One real import, then the clean project and every mutant run the same assertions."""

    @classmethod
    def setUpClass(cls) -> None:
        version = subprocess.run([GODOT, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        if not version.startswith("4.8."):
            raise unittest.SkipTest(f"SKIPPED: Godot 4.8 needed, found {version}")

    def setUp(self) -> None:
        super().setUp()
        self.draw_world()
        self.project = self.dir / "game"
        self.project.mkdir()
        self.ok("export", "godot", "--animation", self.dir / "hero" / "animation.json", "--map",
                self.dir / "meadow" / "map.json", "--out", self.project / "art")
        (self.project / "project.godot").write_text(
            'config_version=5\n\n[application]\n\nconfig/name="art2d check"\nconfig/features=PackedStringArray("4.8")\n',
            encoding="utf-8")
        (self.project / "check.gd").write_text(GODOT_CHECK, encoding="utf-8")
        clips = {"idle": {"loop": 2, "ms": [400, 300]}, "walk": {"loop": 1, "ms": [80] * 8},
                 "hit": {"loop": 0, "ms": [50] * 5}}
        (self.project / "expected.json").write_text(json.dumps({"clips": clips, "cells": 12 * 7}), encoding="utf-8")

    def godot(self, project: Path, *args: str) -> tuple[int, str]:
        done = subprocess.run([GODOT, "--headless", "--path", str(project), *args], capture_output=True, text=True,
                              timeout=90)
        return done.returncode, done.stdout + done.stderr

    def bad_imports(self, project: Path) -> list[str]:
        code, log = self.godot(project, "--import")
        self.assertEqual(code, 0, log)
        sidecars = sorted((project / "art").glob("*.import"))
        pictures = sorted((project / "art").glob("*.png"))
        self.assertEqual(len(sidecars), len(pictures), "every image gets an import file")
        return [path.name for path in sidecars if "valid=false" in path.read_text(encoding="utf-8")]

    def check(self, project: Path) -> tuple[bool, str]:
        code, log = self.godot(project, "--fixed-fps", "60", "--script", "res://check.gd")
        return code == 0 and "ART2D_CHECK OK" in log and not ENGINE_ERROR.search(log), log

    def test_round_trip_and_mutants(self) -> None:
        self.assertEqual(self.bad_imports(self.project), [])
        ok, log = self.check(self.project)
        self.assertTrue(ok, log)
        events = json.loads((self.project / "art" / "hero.events.json").read_text(encoding="utf-8"))
        self.assertEqual(events["clips"]["walk"][1], {"frame": 4, "name": "step", "timeMs": 320})

        mutants = [
            ("corrupt SpriteFrames", "hero.frames.tres", r'SubResource\("AtlasTexture_\d+"\)', 'SubResource("gone")', 1,
             "SpriteFrames did not load"),
            ("wrong loop mode", "hero.frames.tres", r'"loop": 2', '"loop": 1', 1, "idle loop: got 1, expected 2"),
            ("wrong duration", "hero.frames.tres", r'"duration": 4\.0', '"duration": 5.0', 1, "idle ms 0"),
            ("walkable left unset", "meadow.tileset.tres", r"(?m)^\d+:\d+/0/custom_data_0 = true\n", "", 0, "grass is walkable"),
            ("no navigation", "meadow.tileset.tres", r"(?m)^\d+:\d+/0/navigation_layer_0/polygon = .*\n", "", 0,
             "grass has navigation"),
            ("no world bounds", "meadow.tscn", r'(?ms)^\[node name="\w+" type="CollisionShape2D" parent="WorldBounds"\].*?\n\n',
             "", 0, "world bounds"),
            ("inherited filter", "meadow.tscn", r"texture_filter = 1\n", "", 0, "map filter"),
            ("prop without its shape", "meadow.tscn", r'(?ms)^\[node name="Shape" [^\]]*parent="Props/tree-a"\].*?\n\n', "", 1,
             "tree-a body"),
        ]
        for name, file, pattern, replacement, count, reason in mutants:
            with self.subTest(mutant=name):
                mutant = self.dir / "mutant"
                shutil.copytree(self.project, mutant)
                target = mutant / "art" / file
                changed, hits = re.subn(pattern, replacement, target.read_text(encoding="utf-8"), count=count)
                self.assertGreater(hits, 0, "the mutation must change the file")
                target.write_text(changed, encoding="utf-8")
                ok, log = self.check(mutant)
                self.assertFalse(ok, "mutant survived")
                self.assertIn(reason, log)
                shutil.rmtree(mutant)

    def test_a_broken_image_is_seen_as_an_invalid_import(self) -> None:
        (self.project / "art" / "hero.png").write_bytes(b"\x89PNG\r\n\x1a\n broken")
        self.assertEqual(self.bad_imports(self.project), ["hero.png.import"])

    def test_walk_area_materials_and_round_portals_load(self) -> None:
        folder = self.dir / "meadow"
        image = np.zeros((112, 192, 4), np.uint8)
        image[60:62, 20:60] = (255, 0, 0, 255)
        image[80:90, 100:110] = (0, 0, 255, 255)
        data = png_bytes(image)
        (folder / "mat.png").write_bytes(data)
        doc = json.loads((folder / "map.json").read_text(encoding="utf-8"))
        doc |= {"id": "extra", "materialMap": {"path": "mat.png", "sha256": sha256_bytes(data), "materials": {
                    "plank": {"color": "#ff0000", "class": "one_way"}, "rock": {"color": "#0000ff", "class": "solid"}}},
                "collision": {"walk": [{"polygon": [[4, 4], [188, 4], [188, 108], [4, 108]],
                                        "holes": [[[60, 90], [70, 90], [65, 100]]]}],
                              "solids": [{"shape": "ellipse", "cx": 20, "cy": 80, "rx": 6, "ry": 6}]},
                "portals": [{"id": "well", "trigger": {"shape": "circle", "cx": 140, "cy": 100, "r": 6}}]}
        path = folder / "extra.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.ok("export", "godot", "--map", path, "--out", self.project / "extra")
        (self.project / "extra.gd").write_text('''extends SceneTree
func _initialize() -> void:
	var map := (load("res://extra/extra.tscn") as PackedScene).instantiate() as Node2D
	root.add_child(map)
	for i in 3:
		await physics_frame
	var query := PhysicsPointQueryParameters2D.new()
	query.collide_with_areas = true
	var found: Array[String] = []
	for at: Vector2 in [Vector2(65, 93), Vector2(105, 85), Vector2(20, 80), Vector2(140, 100), Vector2(40, 61), Vector2(20, 100)]:
		query.position = at
		var hits := map.get_world_2d().direct_space_state.intersect_point(query)
		found.append(str(hits[0].collider.name) if hits else "-")
	print("FOUND ", ",".join(found), " ", (map.get_node("Materials/OneWay0") as CollisionShape2D).one_way_collision)
	var ray := PhysicsRayQueryParameters2D.create(Vector2(120, 20), Vector2(200, 20))
	print("EDGE ", map.get_world_2d().direct_space_state.intersect_ray(ray).position)
	quit(0)
''', encoding="utf-8")
        self.assertEqual(self.godot(self.project, "--import")[0], 0)
        _, log = self.godot(self.project, "--script", "res://extra.gd")
        self.assertIn("FOUND WalkBounds,Materials,Solids,well,Materials,- true", log)
        self.assertIn("EDGE (188.0, 20.0)", log)
        self.assertIsNone(ENGINE_ERROR.search(log), log)


class SkillTests(unittest.TestCase):
    def test_every_command_the_skill_shows_parses(self) -> None:
        parser = cli.build_parser()
        shown = []
        for path in [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]:
            shown += re.findall(r"^python3 tools/art2d/cli\.py (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
        self.assertGreater(len(shown), 10)
        commands = set()
        for line in shown:
            with self.subTest(command=line), contextlib.redirect_stderr(io.StringIO()):
                commands.add(parser.parse_args(line.split()).command)
        self.assertEqual(commands, {"draw", "matte", "snap", "qc", "register", "loop", "locality", "team-mask", "map", "export"})

    def test_the_specs_in_the_references_draw(self) -> None:
        text = (SKILL / "references" / "pixelspec.md").read_text(encoding="utf-8")
        specs = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", text, re.DOTALL)]
        drawn = {spec["schema"] for spec in specs if "schema" in spec}
        self.assertEqual(drawn, {"art2d.pixelspec.v1", "art2d.autotile.v1"})
        for spec in specs:
            if spec.get("schema") == "art2d.pixelspec.v1":
                pixelspec.render(spec)
            elif "schema" in spec:
                self.assertEqual(failed(autotile.build(spec, REPO_ROOT)[1]), set())


if __name__ == "__main__":
    unittest.main()
