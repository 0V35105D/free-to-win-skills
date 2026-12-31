#!/usr/bin/env python3
"""Tests for tools/web_proto: scaffold, verdict rules and planted browser faults (stdlib-only).

Offline tests always run. Project tests need the npm registry. Browser tests also need Chromium, which is downloaded to a
temp folder unless Playwright already finds it; set PLAYWRIGHT_BROWSERS_PATH to a kept folder to skip that download.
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
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOL_DIR = REPO_ROOT / "tools" / "web_proto"
SCAFFOLD = TOOL_DIR / "scaffold.py"
TEMPLATES = ("canvas", "three")
NODE = shutil.which("node")
NPM = shutil.which("npm")
NETWORK_ERROR_RE = re.compile(r"ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|ETIMEDOUT|ENETUNREACH|ERR_SOCKET_TIMEOUT")
EXACT_VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
# Each software-rendered browser needs about two cores, or it misses the frames that prove the canvas moves.
BROWSER_WORKERS = max(1, min(4, (os.cpu_count() or 1) // 2))


def _strict_mode() -> bool:
    return os.environ.get("FTW_STRICT_WEB_PROTO", "").strip().lower() in ("1", "true", "yes")


def _missing_dep(message: str) -> Exception:
    return AssertionError(f"STRICT: {message}") if _strict_mode() else unittest.SkipTest(message)


def run_scaffold(template: str, out: Path, *extra: str, name: str = "demo") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCAFFOLD), "--template", template, "--out", str(out), "--name", name, *extra],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )


def run_node(script: str, payload: Any = None) -> Any:
    """Run an ES module snippet with `input` parsed from stdin; it answers with one JSON value."""
    prelude = 'import { readFileSync } from "node:fs"; const input = JSON.parse(readFileSync(0, "utf8"));\n'
    proc = subprocess.run(
        [str(NODE), "--input-type=module", "-e", prelude + script],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"node failed: {proc.stderr}")
    return json.loads(proc.stdout)


def rules(report: dict[str, Any]) -> set[str]:
    """Names of the rules that failed: each reason reads 'rule: detail'."""
    return {reason.split(":", 1)[0] for reason in report["reasons"]}


def make_png(rows: list[bytes], *, filters: list[int] | None = None) -> str:
    """Encode RGB rows as a PNG (hex), using the given PNG filter type for each row."""
    bpp = 3

    def encode(y: int, kind: int) -> bytes:
        row, prev = rows[y], rows[y - 1] if y else bytes(len(rows[y]))
        out = bytearray([kind])
        for x, value in enumerate(row):
            a = row[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            p = a + b - c
            paeth = min((a, b, c), key=lambda v: abs(p - v))
            out.append((value - (0, a, b, (a + b) // 2, paeth)[kind]) & 0xFF)
        return bytes(out)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    kinds = filters or [0] * len(rows)
    header = struct.pack(">IIBBBBB", len(rows[0]) // bpp, len(rows), 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"".join(encode(y, kinds[y]) for y in range(len(rows))))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")).hex()


class TestScaffold(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def scaffold(self, template: str) -> Path:
        out = self.tmp / template
        proc = run_scaffold(template, out)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return out

    def test_both_templates_are_complete_and_pinned(self) -> None:
        for template in TEMPLATES:
            with self.subTest(template=template):
                out = self.scaffold(template)
                pkg = json.loads((out / "package.json").read_text(encoding="utf-8"))
                self.assertEqual(pkg["name"], "demo")
                deps = {**pkg.get("dependencies", {}), **pkg["devDependencies"]}
                expected = {"@playwright/test", "typescript", "vite", "vitest"}
                if template == "three":
                    expected |= {"three", "@types/three"}
                self.assertEqual(set(deps), expected)
                for name, version in deps.items():
                    self.assertRegex(version, rf"^{EXACT_VERSION_RE.pattern}$", f"{name} is not pinned")
                for rel in ("tsconfig.json", "verify.input.json"):
                    json.loads((out / rel).read_text(encoding="utf-8"))
                for rel in ("index.html", "vite.config.ts", "verify.mjs", ".gitignore", "README.md"):
                    self.assertTrue((out / rel).is_file(), rel)
                for rel in ("config", "rng", "sim", "sim.test", "render", "main"):
                    self.assertTrue((out / "src" / f"{rel}.ts").is_file(), rel)
                self.assertIn("node_modules/", (out / ".gitignore").read_text(encoding="utf-8"))
                everything = "\n".join(p.read_text(encoding="utf-8") for p in out.rglob("*") if p.is_file())
                self.assertNotIn("__NAME__", everything)
                self.assertNotRegex(everything.lower(), r"phaser|pixi")

    def test_window_game_contract_and_simulation_rules(self) -> None:
        for template in TEMPLATES:
            with self.subTest(template=template):
                src = self.scaffold(template) / "src"
                main = (src / "main.ts").read_text(encoding="utf-8")
                hook = main[main.index("window.game = {") :]
                for member in ("get scene()", "get state()", "press(", "hold(", "step("):
                    self.assertIn(member, hook)
                self.assertIn("STEP_SECONDS = 1 / 60", (src / "config.ts").read_text(encoding="utf-8"))
                self.assertIn("function mulberry32", (src / "rng.ts").read_text(encoding="utf-8"))
                sim = (src / "sim.ts").read_text(encoding="utf-8")
                self.assertIn('"title" | "play" | "lose"', sim)
                self.assertNotRegex(sim, r"Math\.random\(|Date\.now|performance\.|document\.|window\.")

    def test_checker_is_copied_so_the_project_is_standalone(self) -> None:
        out = self.scaffold("canvas")
        for module in ("verify_browser.mjs", "verdict.mjs"):
            self.assertEqual((out / "scripts" / module).read_bytes(), (TOOL_DIR / module).read_bytes())
        self.assertIn("./scripts/verify_browser.mjs", (out / "verify.mjs").read_text(encoding="utf-8"))

    def test_three_ships_its_mit_notice(self) -> None:
        out = self.scaffold("three")
        notice = (out / "public" / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
        version = json.loads((out / "package.json").read_text(encoding="utf-8"))["dependencies"]["three"]
        for part in (f"three.js {version}", "The MIT License", "three.js authors", "Permission is hereby granted"):
            self.assertIn(part, notice)
        self.assertFalse((self.scaffold("canvas") / "public").exists())

    def test_handoff_template(self) -> None:
        text = (self.scaffold("canvas") / "godot-handoff.md").read_text(encoding="utf-8")
        for part in ("## Brief", "## Keep pins", "pixels to meters", "## Seeded input log", "## Reference captures"):
            self.assertIn(part, text)
        self.assertIn("## Playtest notes", text)
        self.assertIn("never code", text)
        self.assertIn("| Speed | px/s |", text)

    def test_refuses_non_empty_folder_without_force(self) -> None:
        out = self.tmp / "taken"
        out.mkdir()
        self.assertEqual(run_scaffold("canvas", out).returncode, 0, "an empty folder is fine")
        config, own = out / "src" / "config.ts", out / "notes.md"
        config.write_text("edited", encoding="utf-8")
        own.write_text("mine", encoding="utf-8")

        refused = run_scaffold("canvas", out)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("not empty", refused.stderr)
        self.assertEqual(config.read_text(encoding="utf-8"), "edited")

        self.assertEqual(run_scaffold("canvas", out, "--force").returncode, 0)
        self.assertNotEqual(config.read_text(encoding="utf-8"), "edited")
        self.assertEqual(own.read_text(encoding="utf-8"), "mine", "--force must leave other files alone")

    def test_rejects_unknown_template_bad_name_and_file_target(self) -> None:
        for template in ("phaser", "pixi", "none"):
            proc = run_scaffold(template, self.tmp / template)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("invalid choice", proc.stderr)
            self.assertFalse((self.tmp / template).exists())
        for name in ("Demo", "../up", "a b", "", 'x"y'):
            proc = run_scaffold("canvas", self.tmp / "bad", name=name)
            self.assertEqual(proc.returncode, 2, name)
            self.assertIn("invalid --name", proc.stderr)
        target = self.tmp / "file"
        target.write_text("x", encoding="utf-8")
        self.assertEqual(run_scaffold("canvas", target).returncode, 2)


@unittest.skipUnless(NODE, "SKIPPED: node is not installed, verdict rules not checked")
class TestVerdictOffline(unittest.TestCase):
    CLEAN: dict[str, Any] = {
        "errors": [],
        "failedRequests": [],
        "scriptedFailures": [],
        "liveSeconds": 5.01,
        "liveTicks": 300,
        "blankFrame": False,
        "frozenFrame": False,
        "screenshot": "verify.png",
    }

    def judge(self, reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
        url = json.dumps((TOOL_DIR / "verdict.mjs").as_uri())
        return run_node(
            f"const {{ judge }} = await import({url}); console.log(JSON.stringify(input.map(judge)));", reports
        )

    def test_clean_live_report_passes(self) -> None:
        self.assertEqual(self.judge([self.CLEAN]), [{"status": "PASS", "reasons": []}])

    def test_each_planted_fault_fails_for_its_own_reason(self) -> None:
        faults: list[tuple[str, dict[str, Any]]] = [
            ("console.error", {"errors": [{"kind": "console.error", "message": "planted"}]}),
            ("pageerror", {"errors": [{"kind": "pageerror", "message": "planted"}]}),
            ("failedRequest", {"failedRequests": [{"url": "/x.png", "reason": "HTTP 404"}]}),
            ("scripted", {"scriptedFailures": ["planted"]}),
            ("blankFrame", {"blankFrame": True}),
            ("frozenFrame", {"frozenFrame": True}),
            ("liveTicks", {"liveTicks": 0}),
            ("liveSeconds", {"liveSeconds": 4.9}),
            ("screenshot", {"screenshot": None}),
        ]
        verdicts = self.judge([{**self.CLEAN, **fault} for _, fault in faults])
        self.assertEqual(len(verdicts), len(faults))
        for (rule, _), verdict in zip(faults, verdicts):
            with self.subTest(rule=rule):
                self.assertEqual(verdict["status"], "FAIL")
                self.assertEqual(len(verdict["reasons"]), 1)
                self.assertEqual(rules(verdict), {rule})

    def test_missing_evidence_never_passes(self) -> None:
        keys = list(self.CLEAN)
        reports = [{k: v for k, v in self.CLEAN.items() if k != key} for key in keys]
        for key, verdict in zip(keys, self.judge(reports)):
            with self.subTest(missing=key):
                self.assertEqual(verdict["status"], "FAIL")
                self.assertEqual(len(verdict["reasons"]), 1)

    def test_strict_mode_converts_skips_to_failures(self) -> None:
        from unittest import mock

        with mock.patch.dict(os.environ, {"FTW_STRICT_WEB_PROTO": "1"}):
            self.assertIsInstance(_missing_dep("no browser"), AssertionError)
        with mock.patch.dict(os.environ, {"FTW_STRICT_WEB_PROTO": ""}):
            self.assertIsInstance(_missing_dep("no browser"), unittest.SkipTest)

    def test_blank_and_frozen_frames_are_judged_from_pixels(self) -> None:
        flat = [bytes([29, 36, 48] * 20) for _ in range(20)]
        dot = list(flat)
        dot[10] = flat[10][:30] + bytes([255, 0, 0]) + flat[10][33:]
        bleed = [bytes(60), *flat[1:]]
        noisy = [bytes((x * 7 + y * 13) % 256 for x in range(60)) for y in range(20)]
        all_filters = [y % 5 for y in range(20)]
        url = json.dumps((TOOL_DIR / "verdict.mjs").as_uri())
        got = run_node(
            f"""const {{ decodePng, isBlankPng, isFrozen }} = await import({url});
            const png = (name) => Buffer.from(input[name], "hex");
            const frames = (...list) =>
              isFrozen(list.map(([run, name, late = false]) => ({{ run, late, png: png(name) }})));
            console.log(JSON.stringify({{
              flat: isBlankPng(png("flat")), dot: isBlankPng(png("dot")), bleed: isBlankPng(png("bleed")),
              filters: decodePng(png("noisy")).pixels.toString("hex"),
              moving: frames([0, "flat"], [0, "dot", true], [0, "flat", true]),
              frozenLate: frames([0, "flat"], [0, "dot"], [0, "dot"]),
              acrossRuns: frames([0, "dot", true], [1, "dot", true], [1, "flat", true]),
              nothing: frames(), single: frames([0, "dot", true]),
              neverComparable: frames([0, "dot", true], [1, "flat", true]),
              onlyEarly: frames([0, "flat"], [0, "dot"]), oneLate: frames([0, "flat"], [0, "dot", true]),
            }}));""",
            {
                "flat": make_png(flat, filters=all_filters),
                "dot": make_png(dot, filters=all_filters),
                "bleed": make_png(bleed),
                "noisy": make_png(noisy, filters=all_filters),
            },
        )
        self.assertEqual(got.pop("filters"), b"".join(noisy).hex(), "PNG filters decoded wrongly")
        self.assertEqual(
            got,
            {
                "flat": True,
                "dot": False,
                "bleed": True,
                "moving": False,
                "frozenLate": True,
                "acrossRuns": False,
                "nothing": None,
                "single": None,
                "neverComparable": None,
                "onlyEarly": None,
                "oneLate": None,
            },
        )

    def test_static_server_stays_on_loopback_and_inside_its_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dist"
            root.mkdir()
            (root / "index.html").write_text("home", encoding="utf-8")
            (Path(tmp) / "secret.txt").write_text("secret", encoding="utf-8")
            url = json.dumps((TOOL_DIR / "verify_browser.mjs").as_uri())
            got = run_node(
                f"""const {{ serveStatic }} = await import({url});
                const server = await serveStatic(input);
                const get = async (path) => {{
                  const r = await fetch(server.url + path);
                  return [r.status, await r.text()];
                }};
                const out = {{ host: new URL(server.url).hostname, home: await get("/"), query: await get("/?manual=1"),
                  missing: await get("/nope.js"), escape: await get("/..%2fsecret.txt"), bad: await get("/%zz") }};
                await server.close();
                out.closed = await fetch(server.url).then(() => false, () => true);
                console.log(JSON.stringify(out));""",
                str(root),
            )
        self.assertEqual(
            got,
            {
                "host": "127.0.0.1",
                "home": [200, "home"],
                "query": [200, "home"],
                "missing": [404, ""],
                "escape": [404, ""],
                "bad": [404, ""],
                "closed": True,
            },
        )


LIVE_LOOP = 'if (!params.has("manual")) {'
CANVAS_DRAW = "  return (state) => {\n"
CANVAS_PAINT = re.compile(r"    ctx\.fillStyle = state\.scene.*?(?=  \};\n)", re.DOTALL)
THREE_DRAW = "    renderer.render(scene, camera);\n"
APPEND = None

# name: (template, file, text to replace or APPEND, replacement, rules that must fail)
MUTANTS: dict[str, tuple[str, str, Any, str, set[str]]] = {
    "console-error": (
        "canvas", "main.ts", APPEND, 'console.error("planted console error");', {"console.error"},
    ),
    "thrown-error": (
        "canvas", "main.ts", APPEND, 'setTimeout(() => { throw new Error("planted throw"); }, 0);', {"pageerror"},
    ),
    "missing-file": (
        # Chromium also logs every failed load as a console error.
        "canvas", "main.ts", APPEND, 'void fetch("./planted.json");', {"failedRequest", "console.error"},
    ),
    "refused-request": (
        "canvas", "main.ts", APPEND, 'fetch("http://127.0.0.1:1/planted").catch(() => {});',
        {"failedRequest", "console.error"},
    ),
    "frozen-canvas": (
        "canvas", "render.ts", CANVAS_DRAW,
        "  let frames = 0;\n  return (state) => {\n    if (++frames > 60) return;\n", {"frozenFrame"},
    ),
    "frozen-webgl": (
        "three", "render.ts", THREE_DRAW, "    if (state.tick < 60) renderer.render(scene, camera);\n", {"frozenFrame"},
    ),
    "blank-canvas": (
        # The flat colour changes every step, so only the blank rule can catch it.
        "canvas", "render.ts", CANVAS_PAINT,
        "    ctx.fillStyle = `rgb(${state.tick % 256} 0 0)`;\n    ctx.fillRect(0, 0, width, height);\n",
        {"blankFrame"},
    ),
    "works-only-in-manual": (
        "canvas", "main.ts", LIVE_LOOP, 'if (params.has("never")) {',
        {"harness", "liveSeconds", "liveTicks", "blankFrame", "frozenFrame", "screenshot"},
    ),
    "dead-controls": ("canvas", "main.ts", "if (down) held.add(action);", "if (down) return;", {"scripted"}),
    "unseeded-random": ("canvas", "sim.ts", "mulberry32(state)", "Math.random()", {"scripted"}),
}


@unittest.skipUnless(NODE and NPM, "SKIPPED: node or npm is not installed, project and browser runs not checked")
class TestRealProject(unittest.TestCase):
    """npm install, typecheck, unit tests, build and real browser runs in a temp folder."""

    tmp: Path
    env: dict[str, str]
    steps: dict[tuple[str, str], subprocess.CompletedProcess[str]]
    clean: dict[str, tuple[int, dict[str, Any]]]
    mutants: dict[str, tuple[int, dict[str, Any]]]
    no_browser: str | None = None

    @classmethod
    def sh(cls, cwd: Path, *cmd: str, timeout: int = 120, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            cmd, cwd=cwd, env={**cls.env, **env}, text=True, capture_output=True, timeout=timeout, check=False
        )

    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="web-proto-")
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name)
        cls.env = {**os.environ, "NO_COLOR": "1"}  # CI turns colour on, which splits the text matched below
        cls.steps, cls.clean, cls.mutants = {}, {}, {}
        offline = _missing_dep("SKIPPED: npm registry not reachable, project and browser runs not checked")
        reachable = False
        for _attempt in range(2):
            try:
                # npm install can hang for minutes on a dead registry, so ask one small question first.
                cls.sh(cls.tmp, str(NPM), "view", "vite", "version", "--prefer-online", timeout=30)
                reachable = True
                break
            except subprocess.TimeoutExpired:
                continue
        if not reachable:
            raise offline
        with ThreadPoolExecutor(BROWSER_WORKERS) as pool:
            for proc in pool.map(cls.install, TEMPLATES):
                if proc.returncode != 0 and NETWORK_ERROR_RE.search(proc.stderr):
                    raise offline
                if proc.returncode != 0:
                    raise AssertionError(f"npm install failed: {proc.stderr}")
            browser = pool.submit(cls.find_browser)
            jobs = {
                (template, step): pool.submit(cls.sh, cls.tmp / template, str(NPM), "run", step)
                for template in TEMPLATES
                for step in ("typecheck", "test")
            }
            cls.steps.update({key: job.result() for key, job in jobs.items()})
            cls.no_browser = browser.result()
            if cls.no_browser is None:
                clean = {name: pool.submit(cls.verify, cls.tmp / name) for name in TEMPLATES}
                mutants = {name: pool.submit(cls.run_mutant, name) for name in MUTANTS}
                cls.clean = {name: job.result() for name, job in clean.items()}
                cls.mutants = {name: job.result() for name, job in mutants.items()}

    @classmethod
    def install(cls, template: str) -> subprocess.CompletedProcess[str]:
        out = cls.tmp / template
        made = run_scaffold(template, out, name=f"demo-{template}")
        if made.returncode != 0:
            return made
        cmd = [str(NPM), "install", "--ignore-scripts", "--no-audit", "--no-fund"]
        try:
            installed = cls.sh(out, *cmd, timeout=240)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 1, "", "ETIMEDOUT: npm install took over 240 s")
        if installed.returncode == 0:
            cls.steps[template, "build"] = cls.sh(out, str(NPM), "run", "build")
        return installed

    @classmethod
    def find_browser(cls) -> str | None:
        """Use the Chromium Playwright already finds, else download one to temp. Returns why neither worked."""
        project = cls.tmp / "canvas"
        launch = (
            'const { chromium } = require("@playwright/test");'
            "chromium.launch().then((b) => b.close()).catch((e) => { console.error(e.message); process.exit(1); });"
        )
        if cls.sh(project, str(NODE), "-e", launch).returncode == 0:
            return None
        cls.env["PLAYWRIGHT_BROWSERS_PATH"] = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or str(
            Path(tempfile.gettempdir()) / "ftw-playwright-browsers"
        )
        cli = project / "node_modules" / "@playwright" / "test" / "cli.js"
        try:
            got = cls.sh(project, str(NODE), str(cli), "install", "chromium", "--only-shell", timeout=600)
        except subprocess.TimeoutExpired:
            return "Chromium download timed out"
        if got.returncode != 0:
            return f"Chromium could not be downloaded: {got.stderr.strip()[-300:]}"
        started = cls.sh(project, str(NODE), "-e", launch)
        return None if started.returncode == 0 else f"Chromium does not start here: {started.stderr.strip()[:300]}"

    @classmethod
    def verify(cls, project: Path, **env: str) -> tuple[int, dict[str, Any]]:
        proc = cls.sh(project, str(NODE), "verify.mjs", **env)
        report = json.loads((project / "artifacts" / "verify-report.json").read_text(encoding="utf-8"))
        return proc.returncode, report

    @classmethod
    def run_mutant(cls, name: str) -> tuple[int, dict[str, Any]]:
        template, file, old, new, _ = MUTANTS[name]
        project = cls.tmp / f"mutant-{name}"
        run_scaffold(template, project)
        (project / "node_modules").symlink_to(cls.tmp / template / "node_modules")
        path = project / "src" / file
        source = path.read_text(encoding="utf-8")
        if old is APPEND:
            changed = f"{source}\n{new}\n"
        elif isinstance(old, re.Pattern):
            changed = old.sub(lambda _: new, source, count=1)
        else:
            changed = source.replace(old, new, 1)
        if changed == source:
            raise AssertionError(f"{name}: the fault was not planted")
        path.write_text(changed, encoding="utf-8")
        built = cls.sh(project, str(NPM), "run", "build")
        if built.returncode != 0:
            raise AssertionError(f"{name}: build failed: {built.stderr}")
        return cls.verify(project)

    def need_browser(self) -> None:
        if self.no_browser:
            raise _missing_dep(f"SKIPPED live browser runs only: {self.no_browser}")

    def test_typecheck_unit_tests_and_build(self) -> None:
        for template in TEMPLATES:
            for step in ("typecheck", "test", "build"):
                with self.subTest(template=template, step=step):
                    proc = self.steps[template, step]
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertRegex(self.steps[template, "test"].stdout, r"Tests\s+6 passed")
            self.assertTrue((self.tmp / template / "dist" / "index.html").is_file())
        notice = self.tmp / "three" / "dist" / "THIRD-PARTY-NOTICES.txt"
        self.assertIn("Permission is hereby granted", notice.read_text(encoding="utf-8"))

    def test_missing_browser_is_not_assessed_and_clears_old_evidence(self) -> None:
        project = self.tmp / "no-browser"
        shutil.copytree(self.tmp / "canvas" / "dist", project / "dist")
        for item in ("scripts", "verify.mjs", "verify.input.json", "package.json", "node_modules"):
            (project / item).symlink_to(self.tmp / "canvas" / item)
        stale = project / "artifacts" / "verify.png"
        stale.parent.mkdir()
        stale.write_text("old", encoding="utf-8")
        proc = self.sh(
            project,
            str(NODE),
            str(TOOL_DIR / "verify_browser.mjs"),
            str(project),
            PLAYWRIGHT_BROWSERS_PATH=str(self.tmp / "empty"),
        )
        report = json.loads((project / "artifacts" / "verify-report.json").read_text(encoding="utf-8"))
        self.assertEqual((proc.returncode, report["status"]), (2, "NOT ASSESSED"))
        self.assertIn("Chromium did not start", report["reasons"][0])
        self.assertFalse(stale.exists())

    def test_clean_projects_pass_five_live_seconds(self) -> None:
        self.need_browser()
        for template in TEMPLATES:
            with self.subTest(template=template):
                code, report = self.clean[template]
                self.assertEqual((code, report["status"], report["reasons"]), (0, "PASS", []))
                self.assertGreaterEqual(report["liveSeconds"], 5)
                self.assertGreater(report["liveTicks"], 0)
                screenshot = self.tmp / template / report["screenshot"]
                self.assertEqual(screenshot.read_bytes()[:4], b"\x89PNG")

    def test_planted_browser_faults_fail_for_the_right_reason(self) -> None:
        self.need_browser()
        caught = 0
        for name, (*_, expected) in MUTANTS.items():
            with self.subTest(mutant=name):
                code, report = self.mutants[name]
                self.assertEqual((code, report["status"]), (1, "FAIL"))
                self.assertEqual(rules(report), expected, report["reasons"])
                caught += 1
        sys.stderr.write(f"\nbrowser runs: {len(self.clean)} clean, {caught}/{len(MUTANTS)} planted faults caught\n")


if __name__ == "__main__":
    unittest.main()
