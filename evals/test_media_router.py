#!/usr/bin/env python3
"""Unit and planted-fault tests for tools/media_router (stdlib-only; the only server is on 127.0.0.1)."""

from __future__ import annotations

import base64
import contextlib
import copy
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

from media_router import Refused, canonical, class1, ledger, prices, providers, sha256_hex  # noqa: E402

CLI = REPO_ROOT / "tools" / "media_router" / "class1.py"
OPENAI_MODEL = "gpt-image-2.5-flare-2026-09-08"
KLING = "fal-ai/kling-video/v2.6/pro/image-to-video"
PNG = b"\x89PNG\r\n\x1a\nmock"
GLB = b"glTFmock"
KEYS = {"OPENAI_API_KEY": "mock-openai", "FAL_KEY": "mock-fal", "MESHY_API_KEY": "mock-meshy"}
TABLE_DAY = datetime.combine(date.fromisoformat(prices.PRICE_TABLE["date"]), datetime.min.time(), timezone.utc)


class MockVendor:
    """A scriptable provider. Handlers take (server, body) and return (status, JSON or bytes)."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict[str, str], Any]] = []
        self.routes: dict[tuple[str, str], Callable[[Any], tuple[int, Any]]] = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _serve(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                outer.requests.append((self.command, self.path, dict(self.headers), body))
                route = outer.routes.get((self.command, self.path), lambda _b: (404, {"error": "no route"}))
                status, reply = route(body)
                data = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
                with contextlib.suppress(OSError):  # the client may have timed out and left
                    self.send_response(status)
                    if 300 <= status < 400:
                        self.send_header("Location", outer.url + "/elsewhere")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            do_GET = do_POST = _serve

            def log_message(self, *args: Any) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.block_on_close = False
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def sent(self, method: str) -> list[tuple[str, str, dict[str, str], Any]]:
        return [r for r in self.requests if r[0] == method]


class RouterCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.vendor = MockVendor()
        self.addCleanup(self.vendor.close)
        self.now = TABLE_DAY + timedelta(hours=12)
        self.env = {
            **KEYS,
            "PATH": "",
            "FTW_CLASS1_CAP_USD": "100",
            "FTW_CLASS1_CAP_CALLS": "10",
        }
        self.tty = True
        self.table = copy.deepcopy(prices.PRICE_TABLE)
        self.job_options: dict[str, Any] = {"poll_interval": 0.0, "poll_deadline": 5.0, "post_timeout": 5.0}
        # Any connection that is not loopback fails the test instead of reaching a vendor.
        real_connect = socket.socket.connect

        def loopback_only(sock: socket.socket, address: Any) -> Any:
            if sock.family != socket.AF_UNIX and address[0] != "127.0.0.1":
                raise AssertionError(f"external connection attempted: {address}")
            return real_connect(sock, address)

        for patcher in (
            mock.patch.object(socket.socket, "connect", loopback_only),
            mock.patch.dict(os.environ, {"no_proxy": "*"}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def deps(self) -> class1.Deps:
        return class1.Deps(
            isatty=lambda: self.tty,
            environ=dict(self.env),
            now=lambda: self.now,
            table=self.table,
            base_urls={"openai": self.vendor.url, "fal": self.vendor.url, "meshy": self.vendor.url + "/openapi/v2"},
            job_options=self.job_options,
        )

    def cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = class1.main([argv[0], "--root", str(self.root), *argv[1:]], self.deps())
        return code, out.getvalue(), err.getvalue()

    def quote(self, *extra: str, provider: str = "openai", operation: str = "text-to-image",
              model: str = OPENAI_MODEL, prompt: str = "a brass key") -> str:
        code, out, err = self.cli(
            "quote", "--provider", provider, "--operation", operation, "--model", model, "--prompt", prompt, *extra
        )
        self.assertEqual(code, 0, err)
        return json.loads(out)["quote_id"]

    def assert_refused(self, result: tuple[int, str, str], reason: str) -> None:
        code, _out, err = result
        self.assertEqual(code, 2, err)
        self.assertIn("REFUSED", err)
        self.assertIn(reason, err)
        self.assertEqual(self.vendor.sent("POST"), [], "a refusal must not send anything")

    def entries(self) -> list[dict[str, Any]]:
        return ledger.parse((self.root / ledger.LEDGER_NAME).read_bytes())

    def events(self) -> list[str]:
        return [e["event"] for e in self.entries()]

    def committed(self, unit: str = "usd_micros") -> int:
        with ledger.Ledger(self.root, lambda: self.now).locked() as session:
            return session.committed(unit)

    def quote_file(self, quote_id: str) -> Path:
        return self.root / class1.QUOTES_DIR / f"{quote_id}.json"

    def reference(self) -> str:
        (self.root / "ref.png").write_bytes(PNG)
        return "ref.png"

    def serve_openai(self, usage: Any = None) -> None:
        reply = {"data": [{"b64_json": base64.b64encode(PNG).decode()}], "usage": usage}
        self.vendor.routes["POST", "/images/generations"] = lambda _b: (200, reply)

    def serve_meshy(self, operation: str = "text-to-3d", task_id: str = "mesh-1", credits: int = 20) -> None:
        done = {
            "id": task_id,
            "status": "SUCCEEDED",
            "consumed_credits": credits,
            "output": {"model_urls": {"glb": f"{self.vendor.url}/files/{task_id}.glb"}},
        }
        self.vendor.routes["POST", f"/openapi/v2/{operation}"] = lambda _b: (202, {"id": task_id, "status": "PENDING"})
        self.vendor.routes["GET", f"/openapi/v2/tasks/{task_id}"] = lambda _b: (200, done)
        self.vendor.routes["GET", f"/files/{task_id}.glb"] = lambda _b: (200, GLB)

    def meshy_quote(self, *extra: str) -> str:
        return self.quote(*extra, provider="meshy", operation="text-to-3d", model="meshy-7.5", prompt="a chest")


class TestQuote(RouterCase):
    def refuse_quote(self, reason: str, **kw: str) -> None:
        args = {"provider": "openai", "operation": "text-to-image", "model": OPENAI_MODEL, "prompt": "x", **kw}
        self.assert_refused(self.cli("quote", *[t for k, v in args.items() for t in (f"--{k}", v)]), reason)

    def test_quote_is_offline_and_needs_no_key(self) -> None:
        self.env = {}
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network used")):
            quote_id = self.quote()
        saved = json.loads(self.quote_file(quote_id).read_text())
        self.assertEqual(saved["plan_sha256"], sha256_hex(canonical(saved["plan"])))
        self.assertEqual(self.events(), ["genesis"])
        self.assertEqual(self.vendor.requests, [])

    def test_unknown_auto_unpinned_and_unpriced_are_refused(self) -> None:
        self.refuse_quote("'auto' is not allowed", provider="auto")
        self.refuse_quote("unknown provider", provider="acme")
        self.refuse_quote("not pinned", model="gpt-image-latest")
        self.refuse_quote("no price", model="gpt-image-9")
        self.refuse_quote("no price", tier="batch")
        self.refuse_quote("quality='standard' is not allowed", param="quality=standard")
        for name in ("suno", "elevenlabs"):
            self.refuse_quote("not implemented", provider=name, operation="text-to-audio")

    def test_openai_standard_tier_is_priced_and_fails_closed_without_its_row(self) -> None:
        plan = json.loads(self.quote_file(self.quote("--tier", "standard")).read_text())["plan"]
        self.assertEqual((plan["tier"], plan["unit"], plan["worst_case"]), ("standard", "usd_micros", 20_000))
        for row in self.table["rows"]:
            if row["provider"] == "openai":
                row["tier"] = "priority"
        self.refuse_quote("tier 'standard'")

    def test_zero_or_missing_price_is_not_free(self) -> None:
        for planted in (0, None):
            self.table["rows"][1]["per_take"]["medium|1024x1024"] = planted
            self.refuse_quote("no price")

    def test_every_allowed_parameter_choice_has_a_price(self) -> None:
        for row in prices.PRICE_TABLE["rows"]:
            allowed = providers.get(row["provider"]).params(row["operation"], row["model"])
            choices = [""]
            for name in row["key"]:
                choices = [f"{c}|{v}" if c else v for c in choices for v in allowed[name][0]]
            self.assertEqual(sorted(choices), sorted(row["per_take"]), row["model"])
            self.assertNotIn("latest", row["model"])

    def test_stale_and_future_price_tables_are_refused(self) -> None:
        self.now = TABLE_DAY + timedelta(days=30)
        self.quote()
        self.now = TABLE_DAY + timedelta(days=31)
        self.refuse_quote("stale")
        self.assert_refused(self.cli("prices"), "stale")
        self.now = TABLE_DAY - timedelta(days=2)
        self.refuse_quote("stale")

    def test_meshy_texture_before_mesh_is_refused(self) -> None:
        texture = {"provider": "meshy", "operation": "retexture", "model": "meshy-7"}
        self.refuse_quote("mesh first", **texture)
        self.refuse_quote("mesh first", **texture, mesh="made-up-task")
        self.refuse_quote("finished mesh first", provider="meshy", operation="text-to-3d", model="meshy-7.5",
                          param="should_texture=true")
        # A mesh that was started but never finished does not count either.
        self.vendor.routes["POST", "/openapi/v2/text-to-3d"] = lambda _b: (202, {"id": "mesh-9"})
        self.vendor.routes["GET", "/openapi/v2/tasks/mesh-9"] = lambda _b: (
            200, {"status": "FAILED", "consumed_credits": 0})
        self.assertEqual(self.cli("submit", self.meshy_quote())[0], 3)
        code, _, err = self.cli("quote", "--provider", "meshy", "--operation", "retexture", "--model", "meshy-7",
                                "--prompt", "x", "--mesh", "mesh-9")
        self.assertEqual(code, 2)
        self.assertIn("mesh first", err)

    def test_reference_rules(self) -> None:
        video = {"provider": "fal", "operation": "image-to-video", "model": KLING}
        self.refuse_quote("exactly 1", **video)
        (self.root / ".env").write_text("SECRET=1")
        self.refuse_quote("must be one of", **video, reference=".env")
        self.refuse_quote("outside the project", **video, reference="../x.png")
        self.refuse_quote("cannot read", **video, reference="missing.png")


class TestSubmitRefusals(RouterCase):
    def test_non_tty_is_refused_and_no_environment_variable_bypasses_it(self) -> None:
        quote_id = self.quote()
        self.tty = False
        self.assert_refused(self.cli("submit", quote_id), "interactive terminal")
        # The real program, as an agent would start it.
        env = {**self.env, "CLASS1_TTY": "1", "FORCE_TTY": "1", "CI": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run([sys.executable, str(CLI), "submit", "--root", str(self.root), quote_id],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(done.returncode, 2)
        self.assertIn("interactive terminal", done.stderr)
        self.assertEqual(self.events(), ["genesis"])
        reads = re.findall(r"(?:environ|env)(?:\.get)?[\[(]\s*\"([A-Z_]+)\"", CLI.read_text())
        self.assertEqual(reads, ["CLAUDE_CODE_REMOTE", "CLAUDECODE"])

    def test_remote_session_and_fake_media_flag_are_refused(self) -> None:
        quote_id = self.quote()
        self.env["CLAUDE_CODE_REMOTE"] = "true"
        self.assert_refused(self.cli("submit", quote_id), "remote session")
        del self.env["CLAUDE_CODE_REMOTE"]
        self.env["CLAUDECODE"] = "1"
        self.assert_refused(self.cli("submit", quote_id), "CLAUDECODE is set")
        del self.env["CLAUDECODE"]
        for value in ("1", "0", ""):
            self.env["FORGE_ROUTE_MEDIA_FAKE"] = value
            self.assert_refused(self.cli("submit", quote_id), "FORGE_ROUTE_MEDIA_FAKE is not supported")

    def test_missing_quote_and_path_tricks_are_refused(self) -> None:
        self.quote()
        self.assert_refused(self.cli("submit", "0" * 16), "no quote")
        self.assert_refused(self.cli("submit", "../../etc/passwd"), "16 hex characters")

    def test_expired_quote_is_refused_at_the_boundary(self) -> None:
        quote_id = self.quote()
        self.now += class1.QUOTE_TTL
        self.assert_refused(self.cli("submit", quote_id), "expired")
        self.now -= class1.QUOTE_TTL + timedelta(hours=1)
        self.assert_refused(self.cli("submit", quote_id), "expired")

    def test_reused_quote_is_refused(self) -> None:
        self.serve_openai()
        quote_id = self.quote()
        self.assertEqual(self.cli("submit", quote_id)[0], 0)
        self.vendor.requests.clear()
        self.assert_refused(self.cli("submit", quote_id), "already used")

    def rewrite(self, quote_id: str, change: Callable[[dict[str, Any]], None], *, rehash: bool) -> str:
        quote = json.loads(self.quote_file(quote_id).read_text())
        change(quote)
        if rehash:
            quote["plan_sha256"] = sha256_hex(canonical(quote["plan"]))
            quote["quote_id"] = quote_id = quote["plan_sha256"][:16]
        self.quote_file(quote_id).write_text(json.dumps(quote))
        return quote_id

    def test_mismatched_quotes_are_refused(self) -> None:
        def plan(**kw: Any) -> Callable[[dict[str, Any]], None]:
            return lambda q: q["plan"].update(kw)

        cases = [
            ("edited plan", plan(takes=5), False, "plan_sha256"),
            ("edited prompt", lambda q: q.update(prompt="other"), False, "prompt does not match"),
            ("lowered worst case", plan(worst_case=1), True, "worst_case changed"),
            ("longer life", plan(expires_at="2099-01-01T00:00:00Z"), True, "expires_at changed"),
            ("foreign ledger", plan(ledger_id="0" * 64), True, "ledger_id changed"),
            ("smuggled parameter", lambda q: q["plan"]["params"].update(n="10"), True, "unknown parameter"),
            ("extra field", plan(base_url="http://127.0.0.1:1"), True, "base_url changed"),
            ("wrong type", plan(takes="1"), True, "takes must be"),
            ("missing field", lambda q: q["plan"].pop("model"), True, "malformed"),
        ]
        for label, change, rehash, reason in cases:
            with self.subTest(label):
                quote_id = self.rewrite(self.quote(), change, rehash=rehash)
                self.assert_refused(self.cli("submit", quote_id), reason)

    def test_changed_reference_file_is_refused(self) -> None:
        quote_id = self.quote("--reference", self.reference(), provider="fal", operation="image-to-video", model=KLING)
        (self.root / "ref.png").write_bytes(PNG + b"!")
        self.assert_refused(self.cli("submit", quote_id), "references changed")

    def test_price_change_unpriced_model_and_stale_table_are_refused_at_submit(self) -> None:
        quote_id = self.quote()
        self.table["rows"][1]["per_take"]["medium|1024x1024"] = 90_000
        self.assert_refused(self.cli("submit", quote_id), "worst_case changed")
        del self.table["rows"][1]
        self.assert_refused(self.cli("submit", quote_id), "no price")
        self.table = copy.deepcopy(prices.PRICE_TABLE)
        self.table["date"] = "2026-01-01"
        self.assert_refused(self.cli("submit", quote_id), "stale")

    def test_cap_minus_one_cent_is_refused_and_exact_cap_passes(self) -> None:
        self.serve_openai()
        quote_id = self.quote("--takes", "2")  # worst case $0.04
        self.env["FTW_CLASS1_CAP_USD"] = "0.03"
        self.assert_refused(self.cli("submit", quote_id), "cap breach")
        self.env["FTW_CLASS1_CAP_USD"] = "0.04"
        self.assertEqual(self.cli("submit", quote_id)[0], 0)
        self.vendor.requests.clear()
        self.env["FTW_CLASS1_CAP_USD"] = "0.05"  # the cap covers the project, not one quote
        self.assert_refused(self.cli("submit", self.quote()), "cap breach")

    def test_missing_or_nonsense_cap_is_refused(self) -> None:
        quote_id = self.quote()
        for value in ("", "0", "-5", "NaN", "Infinity", "lots"):
            self.env["FTW_CLASS1_CAP_USD"] = value
            self.assert_refused(self.cli("submit", quote_id), "FTW_CLASS1_CAP_USD")
        del self.env["FTW_CLASS1_CAP_USD"]
        self.assert_refused(self.cli("submit", quote_id), "FTW_CLASS1_CAP_USD")

    def test_missing_key_is_refused_without_a_reservation(self) -> None:
        quote_id = self.quote()
        for value in (None, "  ", "two words", "line\nbreak"):
            self.env.pop("OPENAI_API_KEY", None)
            if value is not None:
                self.env["OPENAI_API_KEY"] = value
            self.assert_refused(self.cli("submit", quote_id), "OPENAI_API_KEY")
        self.assertEqual(self.events(), ["genesis"])

    def test_missing_ledger_is_refused_and_never_recreated(self) -> None:
        quote_id = self.quote()
        (self.root / ledger.LEDGER_NAME).unlink()
        self.assert_refused(self.cli("submit", quote_id), "missing")
        self.assert_refused(
            self.cli("quote", "--provider", "openai", "--operation", "text-to-image", "--model", OPENAI_MODEL,
                     "--prompt", "x"), "restore it from git")

    def test_corrupt_ledger_is_refused(self) -> None:
        self.serve_openai()
        self.assertEqual(self.cli("submit", self.quote())[0], 0)
        self.vendor.requests.clear()
        quote_id = self.quote()
        path = self.root / ledger.LEDGER_NAME
        good = path.read_bytes()
        lines = good.splitlines(keepends=True)
        reserve = json.loads(lines[1])
        forged = {**{k: v for k, v in reserve.items() if k != "hash"}, "amount": 1}
        forged["hash"] = sha256_hex(canonical(forged))
        cases = {
            "edited amount": (good.replace(b'"amount":20000', b'"amount":10000'), "hash mismatch"),
            "rehashed edit": (lines[0] + canonical(forged).encode() + b"\n" + b"".join(lines[2:]), "broken chain"),
            "deleted line": (lines[0] + b"".join(lines[2:]), "broken chain"),
            "torn last line": (good[:-9], "incomplete"),
            "no genesis": (b"".join(lines[1:]), "broken chain"),
            "empty": (b"", "empty"),
            "not JSON": (good + b"oops\n", "line 5"),
        }
        for label, (planted, reason) in cases.items():
            with self.subTest(label):
                path.write_bytes(planted)
                self.assert_refused(self.cli("submit", quote_id), "ledger is corrupt")
                self.assert_refused(self.cli("verify-ledger"), reason)
        path.write_bytes(good)
        self.assertEqual(self.cli("verify-ledger")[0], 0)


class TestSubmitExecution(RouterCase):
    def test_openai_success_reconciles_usage_and_saves_the_file(self) -> None:
        self.serve_openai({"input_tokens": 10, "output_tokens": 439})
        quote_id = self.quote()
        code, _, err = self.cli("submit", quote_id)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.events(), ["genesis", "reserve", "output", "reconcile"])
        self.assertEqual(self.committed(), 10 * 5 + 439 * 30)
        self.assertEqual((self.root / f"media_out/{quote_id}/take-1.png").read_bytes(), PNG)
        (_, _, headers, body), = self.vendor.sent("POST")
        self.assertEqual(headers["Authorization"], "Bearer mock-openai")
        self.assertEqual((body["model"], body["n"], body["quality"]), (OPENAI_MODEL, 1, "medium"))
        self.assertNotIn("mock-openai", (self.root / ledger.LEDGER_NAME).read_text() + err)
        self.assertIn(quote_id, (self.root / ledger.DISCLOSURE_REL).read_text())

    def test_missing_usage_charges_the_worst_case(self) -> None:
        self.serve_openai(usage={"input_tokens": 1})
        self.cli("submit", self.quote())
        self.assertEqual(self.committed(), 20_000)

    def test_reservation_is_durable_before_the_request_leaves(self) -> None:
        seen: list[list[str]] = []
        synced: list[int] = []
        real_fsync = os.fsync

        def answer(_body: Any) -> tuple[int, Any]:
            seen.append(self.events())
            seen.append([str(len(synced))])
            return 200, {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}

        self.vendor.routes["POST", "/images/generations"] = answer
        quote_id = self.quote()
        with mock.patch.object(os, "fsync", side_effect=lambda fd: (synced.append(fd), real_fsync(fd))[1]):
            self.assertEqual(self.cli("submit", quote_id)[0], 0)
        self.assertEqual(seen, [["genesis", "reserve"], ["1"]])

    def test_failed_reservation_write_sends_nothing_and_leaves_the_ledger_whole(self) -> None:
        quote_id = self.quote()
        before = (self.root / ledger.LEDGER_NAME).read_bytes()
        with mock.patch.object(os, "fsync", side_effect=OSError(28, "No space left on device")):
            self.assert_refused(self.cli("submit", quote_id), "No space left")
        self.assertEqual((self.root / ledger.LEDGER_NAME).read_bytes(), before)

    def test_post_timeout_keeps_the_full_reservation_and_never_retries(self) -> None:
        release = threading.Event()
        self.addCleanup(release.set)
        self.vendor.routes["POST", "/images/generations"] = lambda _b: (release.wait(10), (200, {}))[1]
        self.job_options["post_timeout"] = 0.3
        code, _, err = self.cli("submit", self.quote("--takes", "3"))
        self.assertEqual(code, 3)
        self.assertIn("unknown outcome", err)
        self.assertEqual(len(self.vendor.sent("POST")), 1)
        self.assertEqual(self.committed(), 60_000)
        self.assertEqual(self.entries()[-1]["status"], "ambiguous")

    def test_ambiguous_answers_keep_the_reservation_without_a_retry(self) -> None:
        cases = {
            "server error": (500, {}),
            "gateway timeout": (504, {}),
            "redirect": (302, {}),
            "not JSON": (200, b"<html>"),
            "no image": (200, {"data": []}),
            "moderation after generation": (400, {"error": {"code": "moderation_blocked"}}),
        }
        for label, reply in cases.items():
            with self.subTest(label):
                before = self.committed() if (self.root / ledger.LEDGER_NAME).exists() else 0
                self.vendor.requests.clear()
                self.vendor.routes["POST", "/images/generations"] = lambda _b, reply=reply: reply
                self.assertEqual(self.cli("submit", self.quote())[0], 3)
                self.assertEqual([r[0] for r in self.vendor.requests], ["POST"])
                self.assertEqual(self.committed() - before, 20_000)

    def test_task_creation_is_never_retried(self) -> None:
        release = threading.Event()
        self.addCleanup(release.set)
        self.job_options["post_timeout"] = 0.3
        replies: dict[str, Callable[[Any], tuple[int, Any]]] = {
            "server error": lambda _b: (500, {}),
            "timeout": lambda _b: (release.wait(10), (202, {"id": "late"}))[1],
            "no task ID": lambda _b: (202, {}),
        }
        for label, reply in replies.items():
            with self.subTest(label):
                self.vendor.requests.clear()
                self.vendor.routes["POST", "/openapi/v2/text-to-3d"] = reply
                self.assertEqual(self.cli("submit", self.meshy_quote())[0], 3)
                self.assertEqual([r[0] for r in self.vendor.requests], ["POST"])
        self.assertEqual(self.committed(), 3 * 1_250_000)

    def test_clear_rejection_releases_the_reservation_and_hides_the_key(self) -> None:
        self.vendor.routes["POST", "/images/generations"] = lambda _b: (401, {"error": "bad key mock-openai"})
        code, _, err = self.cli("submit", self.quote())
        self.assertEqual(code, 3)
        self.assertNotIn("mock-openai", err)
        self.assertEqual(self.committed(), 0)
        self.assertEqual(self.entries()[-1]["status"], "rejected")

    def test_rejection_on_a_later_take_still_charges_the_earlier_one(self) -> None:
        good = {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}
        self.vendor.routes["POST", "/images/generations"] = lambda _b: (
            (200, good) if len(self.vendor.sent("POST")) == 1 else (429, {}))
        self.assertEqual(self.cli("submit", self.quote("--takes", "3"))[0], 3)
        self.assertEqual(len(self.vendor.sent("POST")), 2)
        self.assertEqual((self.committed(), self.entries()[-1]["status"]), (20_000, "partial"))

    def test_crash_after_reserving_leaves_the_full_reservation(self) -> None:
        with mock.patch.object(class1, "_run_takes", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.cli("submit", self.quote())
        self.assertEqual(self.committed(), 20_000)

    def test_parallel_submits_cannot_pass_the_cap_together(self) -> None:
        self.serve_openai()
        self.env["FTW_CLASS1_CAP_USD"] = "0.03"  # room for one $0.02 quote
        same = self.quote()
        real_cap = class1._cap

        def slow_cap(unit: str, environ: dict[str, str]) -> int:
            time.sleep(0.05)  # hold the gap between reading the ledger and reserving wide open
            return real_cap(unit, environ)

        patcher = mock.patch.object(class1, "_cap", slow_cap)
        patcher.start()
        self.addCleanup(patcher.stop)
        for label, quotes in {"one quote twice": [same] * 6, "six quotes": [self.quote() for _ in range(6)]}.items():
            with self.subTest(label):
                (self.root / ledger.LEDGER_NAME).write_bytes(
                    (self.root / ledger.LEDGER_NAME).read_bytes().splitlines(keepends=True)[0])
                self.vendor.requests.clear()
                gate = threading.Barrier(len(quotes))
                codes: list[int] = []

                def work(quote_id: str) -> None:
                    gate.wait()
                    codes.append(class1.main(["submit", "--root", str(self.root), quote_id], self.deps()))

                threads = [threading.Thread(target=work, args=(q,)) for q in quotes]
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    for t in threads:
                        t.start()
                    for t in threads:
                        t.join(30)
                self.assertEqual(sorted(codes), [0] + [2] * 5)
                self.assertEqual(len(self.vendor.sent("POST")), 1)
                self.assertEqual(self.events().count("reserve"), 1)
                shutil.rmtree(self.root / class1.OUTPUT_DIR)

    def test_meshy_mesh_then_texture_uses_v2_and_binds_the_mesh(self) -> None:
        self.serve_meshy()
        mesh_quote = self.meshy_quote()
        code, _, err = self.cli("submit", mesh_quote)
        self.assertEqual(code, 0, err)
        body = self.vendor.sent("POST")[0][3]
        self.assertEqual((body["ai_model"], body["should_texture"]), ("meshy-7.5", False))
        self.assertEqual((self.root / f"media_out/{mesh_quote}/take-1.glb").read_bytes(), GLB)
        self.assertNotIn("Authorization", self.vendor.requests[-1][2], "the download must not carry the key")
        self.serve_meshy("retexture", "tex-1", credits=10)
        for mesh in ("mesh-1", sha256_hex(GLB)):
            quote_id = self.quote("--mesh", mesh, provider="meshy", operation="retexture", model="meshy-7")
        self.assertEqual(self.cli("submit", quote_id)[0], 0)
        body = self.vendor.sent("POST")[1][3]
        self.assertEqual((body["input_task_id"], body["texture_model"]), ("mesh-1", "meshy-7"))
        self.assertEqual(self.committed(), 30 * prices.MESHY_CREDIT)
        api_calls = [r[1] for r in self.vendor.requests if not r[1].startswith("/files/")]
        self.assertTrue(all(p.startswith("/openapi/v2/") for p in api_calls), api_calls)
        code, _, err = self.cli("quote", "--provider", "meshy", "--operation", "retexture", "--model", "meshy-7",
                                "--prompt", "x", "--mesh", "tex-1")
        self.assertEqual(code, 2, "a texture task is not a mesh")

    def test_task_id_is_saved_before_the_first_poll(self) -> None:
        self.serve_meshy()
        done = self.vendor.routes["GET", "/openapi/v2/tasks/mesh-1"]
        at_poll: list[Any] = []

        def poll(body: Any) -> tuple[int, Any]:
            at_poll.append(self.entries()[-1])
            return (503, {}) if len(at_poll) == 1 else done(body)  # polls may repeat; the POST may not

        self.vendor.routes["GET", "/openapi/v2/tasks/mesh-1"] = poll
        self.assertEqual(self.cli("submit", self.meshy_quote())[0], 0)
        self.assertEqual((at_poll[0]["event"], at_poll[0]["task_id"]), ("task", "mesh-1"))
        self.assertEqual((len(at_poll), len(self.vendor.sent("POST"))), (2, 1))

    def test_poll_timeout_keeps_the_task_id_and_the_full_reservation(self) -> None:
        self.serve_meshy()
        self.vendor.routes["GET", "/openapi/v2/tasks/mesh-1"] = lambda _b: (200, {"status": "IN_PROGRESS"})
        self.job_options.update(poll_deadline=0.2, poll_interval=0.02)
        self.assertEqual(self.cli("submit", self.meshy_quote())[0], 3)
        self.assertEqual(self.events(), ["genesis", "reserve", "task", "reconcile"])
        self.assertEqual(self.entries()[2]["task_id"], "mesh-1")
        self.assertEqual(self.committed(), 1_250_000)
        self.assertEqual(len(self.vendor.sent("POST")), 1)

    def test_unsaved_task_id_stops_before_polling(self) -> None:
        self.serve_meshy()
        quote_id = self.meshy_quote()
        real = ledger.Session.append

        def fail_on_task(session: ledger.Session, event: str, **fields: Any) -> Any:
            if event == "task":
                raise OSError(28, "No space left on device")
            return real(session, event, **fields)

        with mock.patch.object(ledger.Session, "append", fail_on_task):
            code, _, err = self.cli("submit", quote_id)
        self.assertEqual(code, 3)
        self.assertIn("mesh-1", err)
        self.assertEqual(self.vendor.sent("GET"), [])
        self.assertEqual(self.committed(), 1_250_000)

    def test_failed_download_is_charged_and_the_mesh_stays_usable(self) -> None:
        self.serve_meshy()
        self.vendor.routes["GET", "/files/mesh-1.glb"] = lambda _b: (403, b"")
        code, out, _ = self.cli("submit", self.meshy_quote())
        self.assertEqual((code, self.committed()), (3, 1_250_000))
        self.assertIn("paid, not saved", out)
        self.quote("--mesh", "mesh-1", provider="meshy", operation="retexture", model="meshy-7")

    def test_fal_video_round_trip(self) -> None:
        base = "/fal-ai/kling-video/requests/job-1"
        self.vendor.routes["POST", f"/{KLING}"] = lambda _b: (200, {"request_id": "job-1"})
        self.vendor.routes["GET", f"{base}/status"] = lambda _b: (200, {"status": "COMPLETED"})
        self.vendor.routes["GET", base] = lambda _b: (200, {"video": {"url": f"{self.vendor.url}/v.mp4"}})
        self.vendor.routes["GET", "/v.mp4"] = lambda _b: (200, b"mp4")
        quote_id = self.quote("--reference", self.reference(), provider="fal", operation="image-to-video", model=KLING)
        code, _, err = self.cli("submit", quote_id)
        self.assertEqual(code, 0, err)
        (_, _, headers, body), = self.vendor.sent("POST")
        self.assertEqual((headers["Authorization"], headers["X-Fal-No-Retry"]), ("Key mock-fal", "1"))
        self.assertEqual((body["duration"], body["generate_audio"]), ("5", False))
        self.assertTrue(body["start_image_url"].startswith("data:image/png;base64,"))
        self.assertEqual(self.committed(), 350_000)

    def test_vendor_cli_counts_calls_and_never_sees_paid_keys(self) -> None:
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "codex"
        fake.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            "os.chdir(sys.argv[sys.argv.index('--cd') + 1])\n"
            "json.dump([sorted(os.environ), sys.argv[1:], sys.stdin.read()], open('../../bin/seen.json', 'w'))\n"
            "open('take-1.png', 'wb').write(b'png')\n"
        )
        fake.chmod(0o755)
        quote = lambda: self.quote(provider="codex", model="gpt-6.2-sol")  # noqa: E731
        self.assert_refused(self.cli("submit", quote()), "not on PATH")
        self.env["PATH"] = str(bin_dir)
        self.env["FTW_CLASS1_CAP_CALLS"] = "1"
        code, _, err = self.cli("submit", quote())
        self.assertEqual(code, 0, err)
        names, argv, stdin = json.loads((bin_dir / "seen.json").read_text())
        self.assertFalse(set(names) & set(KEYS), names)
        self.assertEqual(argv[:3], ["exec", "--model", "gpt-6.2-sol"])
        self.assertIn("a brass key", stdin)
        self.assertEqual((self.committed("calls"), self.committed()), (1, 0))
        self.assert_refused(self.cli("submit", quote()), "cap breach")
        self.env["FTW_CLASS1_CAP_CALLS"] = "2"
        fake.write_text(f"#!{sys.executable}\nraise SystemExit(1)\n")
        self.assertEqual(self.cli("submit", quote())[0], 3)
        self.assertEqual(self.committed("calls"), 2)


class TestDisclosure(RouterCase):
    def test_sync_keeps_every_hand_edit(self) -> None:
        self.serve_openai()
        first = self.quote()
        self.assertEqual(self.cli("submit", first)[0], 0)
        path = self.root / ledger.DISCLOSURE_REL
        header, rule, row = path.read_text().splitlines()[2:5]
        cells = ledger._cells(row)
        cells[-2:] = ["Level 1 door", r"repainted \| cropped"]
        # Hand edits: moved column, extra column, prose, a hand-made row, and a stale generated cell.
        cells[ledger.GENERATED_COLUMNS.index("Status")] = "tampered"
        edited = "\n".join([
            "# Assets", "", "Intro I wrote.", "",
            "| Reviewer " + header, "| --- " + rule, "| Sam " + ledger._row(cells),
            "| Sam | hand-made-1 |  |  | drawn by hand |", "", "Footer I wrote.",
        ])
        path.write_text(edited)
        second = self.quote()
        self.assertEqual(self.cli("submit", second)[0], 0)
        lines = path.read_text().splitlines()
        self.assertEqual(lines[:6], edited.splitlines()[:6])
        kept = ledger._cells(lines[6])
        self.assertEqual((kept[0], kept[1], kept[-2:]), ("Sam", first, ["Level 1 door", r"repainted \| cropped"]))
        self.assertIn("completed", kept)
        self.assertNotIn("tampered", kept)
        self.assertEqual(lines[7], "| Sam | hand-made-1 |  |  | drawn by hand |")
        self.assertIn(second, lines[8])
        self.assertEqual(lines[9:], ["", "Footer I wrote."])
        before = path.read_bytes()
        self.assertIn("already current", self.cli("sync-disclosure")[1])
        self.assertEqual(path.read_bytes(), before)

    def test_sync_adds_a_table_to_prose_and_keeps_crlf(self) -> None:
        self.serve_openai()
        path = self.root / ledger.DISCLOSURE_REL
        path.parent.mkdir()
        path.write_text("# Mine\n\nHello.\n")
        self.assertEqual(self.cli("submit", self.quote())[0], 0)
        self.assertTrue(path.read_text().startswith("# Mine\n\nHello.\n\n| Quote ID |"))
        crlf = path.read_bytes().replace(b"\n", b"\r\n")
        path.write_bytes(crlf)
        self.assertEqual(self.cli("submit", self.quote())[0], 0)
        self.assertTrue(path.read_bytes().startswith(crlf))
        self.assertEqual(path.read_bytes().count(b"\n"), path.read_bytes().count(b"\r\n"))

    def test_unreadable_table_is_left_alone_and_the_spend_is_still_recorded(self) -> None:
        self.serve_openai()
        path = self.root / ledger.DISCLOSURE_REL
        path.parent.mkdir()
        path.write_text("| Quote ID | Notes |\n| --- | --- |\n| x | y |\n")
        code, _, err = self.cli("submit", self.quote())
        self.assertEqual(code, 0)
        self.assertIn("was not updated", err)
        self.assertEqual(path.read_text(), "| Quote ID | Notes |\n| --- | --- |\n| x | y |\n")
        self.assertEqual(self.events()[-1], "reconcile")
        self.assert_refused_sync()

    def assert_refused_sync(self) -> None:
        code, _, err = self.cli("sync-disclosure")
        self.assertEqual(code, 2)
        self.assertIn("exactly one of each column", err)


class TestProductionDefaults(unittest.TestCase):
    def test_base_urls_are_https_and_meshy_is_v2_only(self) -> None:
        for name in ("openai", "fal", "meshy"):
            self.assertTrue(providers.get(name).base_url.startswith("https://"), name)
        self.assertTrue(providers.get("meshy").base_url.endswith("/openapi/v2"))
        source = (REPO_ROOT / "tools/media_router/providers/meshy_v2.py").read_text()
        self.assertNotRegex(source, r"/v1\b|latest")

    def test_default_deps_use_the_real_terminal_check(self) -> None:
        self.assertIs(class1.Deps().isatty, class1._stdin_is_tty)
        with mock.patch.object(sys, "stdin", None):
            self.assertFalse(class1._stdin_is_tty())

    def test_registry_refuses_auto_and_empty(self) -> None:
        for name in ("auto", "", "AUTO"):
            with self.assertRaises(Refused):
                providers.get(name)


if __name__ == "__main__":
    unittest.main()
