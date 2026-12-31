#!/usr/bin/env python3
"""tools/art_local against a fake loopback ComfyUI server and real ffmpeg."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools" / "art_local"))
sys.dont_write_bytecode = True

import comfy  # noqa: E402
import video  # noqa: E402

FREE = {"python_module": "nodes", "category": "sampling", "api_node": False}


class FakeComfy(ThreadingHTTPServer):
    """Just enough of ComfyUI's HTTP API, recording every request."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[tuple[str, str, Any]] = []
        self.finishes = True
        self.running = ["job-1"]
        self.nodes: dict[str, Any] = {}
        self.redirect = ""
        self.files = [
            {"filename": "preview.png", "subfolder": "", "type": "temp"},
            {"filename": "a.png", "subfolder": "", "type": "output"},
            {"filename": "b.png", "subfolder": "", "type": "output"},
        ]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}"

    def called(self, method: str, path: str) -> list[Any]:
        return [body for m, p, body in self.requests if m == method and p == path]


class _Handler(BaseHTTPRequestHandler):
    server: FakeComfy

    def log_message(self, *_: Any) -> None:
        pass

    def _send(self, body: bytes, code: int = 200, **headers: str) -> None:
        self.send_response(code)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        srv, parts = self.server, urllib.parse.urlsplit(self.path)
        srv.requests.append(("GET", parts.path, parts.query))
        if srv.redirect:
            return self._send(b"", 302, Location=srv.redirect)
        if parts.path.startswith("/object_info/"):
            kind = urllib.parse.unquote(parts.path.rsplit("/", 1)[1])
            info = srv.nodes.get(kind, FREE)
            return self._send(json.dumps({kind: info} if info else {}).encode())
        if parts.path == "/history/job-1":
            done = {"job-1": {"status": {"status_str": "success", "completed": True}, "outputs": {"9": {"images": srv.files}}}}
            return self._send(json.dumps(done if srv.finishes else {}).encode())
        if parts.path == "/queue":
            return self._send(json.dumps({"queue_running": [[0, j] for j in srv.running], "queue_pending": []}).encode())
        if parts.path == "/view":
            return self._send(b"image:" + urllib.parse.parse_qs(parts.query)["filename"][0].encode())
        return self._send(b"{}", 404)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(("POST", self.path, body))
        self._send(json.dumps({"prompt_id": "job-1", "node_errors": {}}).encode() if self.path == "/prompt" else b"")


class TestLoopbackOnly(unittest.TestCase):
    def test_local_addresses(self) -> None:
        with mock.patch.dict(os.environ, clear=True):
            self.assertEqual(comfy.base_url(), "http://127.0.0.1:8188")
        self.assertEqual(comfy.base_url("http://localhost:9000/"), "http://localhost:9000")
        self.assertEqual(comfy.base_url("http://[::1]:8188"), "http://[::1]:8188")

    def test_remote_addresses_refused(self) -> None:
        for url in (
            "http://example.com:8188", "https://127.0.0.1", "http://192.168.1.5:8188", "http://0.0.0.0:8188",
            "http://127.0.0.1.example.com", "http://127.0.0.1" "@example.com", "http://localhost" "@example.com:8188",  # split: not e-mail addresses
            "http://127.0.0.1:8188/proxy", "ftp://localhost", "localhost:8188", "http://127.0.0.1:port",
        ):
            with self.subTest(url), self.assertRaises(comfy.RemoteHostError):
                comfy.base_url(url)
        with mock.patch.dict(os.environ, {"COMFYUI_URL": "http://example.com"}), self.assertRaises(comfy.RemoteHostError):
            comfy.base_url()


class ComfyCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "gen"
        self.server = FakeComfy()
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        (self.root / "base.safetensors").write_bytes(b"weights")
        self.models = {"base.safetensors": {
            "path": str(self.root / "base.safetensors"), "license": "research-only", "commercial_use": "no"}}
        self.wf = comfy.txt2img("a red potion", "base.safetensors", seed=7)

    def generate(self, **kwargs: Any) -> list[Path]:
        args = {"models": self.models, "timeout": 5, "poll": 0.01} | kwargs
        return comfy.generate(self.server.url, args.pop("wf", self.wf), self.out, "potion", **args)


class TestComfyGenerate(ComfyCase):
    def test_saves_outputs_and_licence_manifest(self) -> None:
        files = self.generate(record={"seed": 7})
        self.assertEqual([p.name for p in files], ["potion.png", "potion_2.png"])
        self.assertEqual(files[0].read_bytes(), b"image:a.png")
        self.assertNotIn("preview.png", str(self.server.requests))  # type == "temp" is never fetched
        text = (self.out / "comfy_manifest.jsonl").read_text(encoding="utf-8")
        line = json.loads(text)
        self.assertEqual(line["models"], [{
            "name": "base.safetensors", "sha256": hashlib.sha256(b"weights").hexdigest(),
            "license": "research-only", "commercial_use": "no"}])
        self.assertEqual((line["commercial_use"], line["cost_usd"], line["seed"]), ("no", 0, 7))
        self.assertNotIn(str(self.root), text)  # no local paths in a file that gets committed

    def test_only_previews_is_an_error(self) -> None:
        self.server.files = self.server.files[:1]
        with self.assertRaisesRegex(comfy.WorkflowError, "saved nothing"):
            self.generate()

    def test_overwrite_refused_before_queueing(self) -> None:
        self.out.mkdir()
        (self.out / "potion_2.png").write_bytes(b"keep")
        with self.assertRaises(comfy.OutputExistsError):
            self.generate()
        self.assertEqual((self.out / "potion_2.png").read_bytes(), b"keep")
        self.assertEqual(self.server.requests, [])

    def test_paid_and_unknown_nodes_refused(self) -> None:
        for label, info in {
            "flag": FREE | {"api_node": True},
            "module": FREE | {"python_module": "comfy_api_nodes.nodes_example"},
            "partner category": FREE | {"category": "partner/image/Example"},
            "old category": FREE | {"category": "api node/image/Example"},
            "unknown to server": None,
        }.items():
            with self.subTest(label), self.assertRaises(comfy.PaidNodeError):
                self.server.nodes = {"KSampler": info}
                self.generate()
        self.server.nodes = {}
        with self.assertRaisesRegex(comfy.PaidNodeError, "credential"):
            self.generate(wf=self.wf | {"99": {"class_type": "SaveImage", "inputs": {"api_key": "x"}}})
        self.assertEqual(self.server.called("POST", "/prompt"), [])

    def test_timeout_cancels_our_running_job(self) -> None:
        self.server.finishes = False
        with self.assertRaises(comfy.JobTimeoutError):
            self.generate(timeout=0.1)
        self.assertEqual(self.server.called("POST", "/queue"), [{"delete": ["job-1"]}])
        self.assertEqual(self.server.called("POST", "/interrupt"), [{"prompt_id": "job-1"}])
        self.assertFalse(self.out.exists())

    def test_timeout_leaves_other_jobs_alone(self) -> None:
        self.server.finishes, self.server.running = False, ["someone-else"]
        with self.assertRaises(comfy.JobTimeoutError):
            self.generate(timeout=0.1)
        self.assertEqual(self.server.called("POST", "/queue"), [{"delete": ["job-1"]}])
        self.assertEqual(self.server.called("POST", "/interrupt"), [])

    def test_model_records_are_mandatory(self) -> None:
        entry = self.models["base.safetensors"]
        for label, models in {
            "missing": {},
            "no licence": {"base.safetensors": entry | {"license": ""}},
            "vague use": {"base.safetensors": entry | {"commercial_use": "maybe"}},
            "no file": {"base.safetensors": entry | {"path": str(self.root / "gone.safetensors")}},
        }.items():
            with self.subTest(label), self.assertRaises(comfy.ModelRecordError):
                self.generate(models=models)
        self.assertEqual(self.server.called("POST", "/prompt"), [])
        with self.assertRaises(comfy.ModelRecordError):
            comfy.txt2img("x", "")

    def test_weakest_licence_wins(self) -> None:
        rows = [{"commercial_use": v} for v in ("yes", "unknown", "no")]
        self.assertEqual([comfy.commercial_use(rows[:n]) for n in range(4)], ["unknown", "yes", "unknown", "no"])

    def test_redirect_and_proxy_cannot_leave_the_machine(self) -> None:
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "no_proxy": ""}):
            self.assertEqual(len(self.generate()), 2)
        self.server.redirect = "http://example.com/"
        with self.assertRaises(comfy.RemoteHostError):
            comfy.status(self.server.url)

    def test_cli(self) -> None:
        models = self.root / "models.json"
        models.write_text(json.dumps(self.models), encoding="utf-8")
        base = ["image", "a red potion", "--models", str(models), "--out", str(self.out)]
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(comfy.main([*base, "--url", self.server.url, "--checkpoint", "base.safetensors"]), 0)
            self.assertEqual(comfy.main([*base, "--url", "http://example.com", "--checkpoint", "base.safetensors"]), 1)
            with self.assertRaises(SystemExit):
                comfy.main([*base, "--url", self.server.url])  # no checkpoint is picked for you
        self.assertIn("a_red_potion.png", out.getvalue())
        self.assertIn("RemoteHostError", err.getvalue())


class TestWorkflowFiles(unittest.TestCase):
    def test_set_by_id_title_and_json(self) -> None:
        wf = {"3": {"class_type": "KSampler", "inputs": {"seed": 1}}, "6": {"class_type": "T", "_meta": {"title": "Prompt"}}}
        out = comfy.apply_set(wf, ["3.seed:=42", "prompt.text=a=b"])
        self.assertEqual((out["3"]["inputs"]["seed"], out["6"]["inputs"]["text"], wf["3"]["inputs"]["seed"]), (42, "a=b", 1))
        for bad in ("3.seed", "seed=1", "3.seed:=x", "9.seed=1"):
            with self.subTest(bad), self.assertRaises(comfy.WorkflowError):
                comfy.apply_set(wf, [bad])

    def test_ui_workflow_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ui.json"
            path.write_text('{"nodes": [], "links": []}', encoding="utf-8")
            with self.assertRaisesRegex(comfy.WorkflowError, r"Export \(API\)"):
                comfy.load_workflow(path)


BITS, W, H = 10, 160, 48


def numbered_video(path: Path, frames: int, rate: str) -> None:
    """Lossless clip whose frame n shows n in binary as black and white bars."""
    raw = b"".join(
        b"".join((b"\xff" if n >> bit & 1 else b"\x00") * (W // BITS) for bit in range(BITS)) * H for n in range(frames)
    )
    subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", rate, "-i", "-",
                    "-c:v", "ffv1", str(path)], input=raw, check=True, timeout=60)


def read_number(image: Any, x: int, y: int) -> int:
    step = W // BITS
    return sum((image.getpixel((x + bit * step + step // 2, y + H // 2))[0] > 127) << bit for bit in range(BITS))


class TestVideoLive(unittest.TestCase):
    """Real ffmpeg. If it is missing these fail: a skipped check is not a pass."""

    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        numbered_video(cls.root / "ten.mkv", 95, "10")
        numbered_video(cls.root / "ntsc.mkv", 300, "30000/1001")

    def sheet_numbers(self, name: str, **kwargs: Any) -> tuple[list[float], list[int]]:
        from PIL import Image

        sheet = self.root / "sheet.png"
        times = video.contact(self.root / name, sheet, cols=4, width=W, **kwargs)
        with Image.open(sheet) as im:
            rgb = im.convert("RGB")
        return times, [read_number(rgb, (i % 4) * W, (i // 4) * (H + 22) + 22) for i in range(len(times))]

    def test_contact_shows_the_labelled_frame(self) -> None:
        for kwargs, frames in (
            ({"every": 2}, [0, 20, 40, 60, 80]),
            ({"every": 0.5, "start": 3.3, "end": 5.3}, [33, 38, 43, 48]),
            ({"every": 0.25, "end": 1}, [0, 2, 5, 7]),
            ({"every": 9.4}, [0, 94]),
            ({"every": 9.5}, [0]),
        ):
            with self.subTest(kwargs):
                times, numbers = self.sheet_numbers("ten.mkv", **kwargs)
                self.assertEqual(numbers, frames)
                self.assertEqual([int(t * 10 + 1e-6) for t in times], frames)

    def test_contact_survives_rounded_ntsc_timestamps(self) -> None:
        times, numbers = self.sheet_numbers("ntsc.mkv", every=1001 / 1000)
        self.assertEqual(numbers, [k * 30 for k in range(len(times))])
        self.assertEqual(len(times), 10)

    def test_default_rounding_would_fail_this_check(self) -> None:
        """The planted fault: without round=up the same clip gives frames from mid-interval."""
        real = video._sampler
        with mock.patch.object(video, "_sampler", lambda *a: real(*a).replace(":round=up", "")):
            _, numbers = self.sheet_numbers("ten.mkv", every=2, end=6)
        self.assertNotEqual(numbers, [0, 20, 40])

    def test_contact_outside_the_clip(self) -> None:
        with self.assertRaisesRegex(video.VideoError, "nothing between"):
            video.contact(self.root / "ten.mkv", self.root / "x.png", start=60)

    def lavfi(self, name: str, graph: str) -> Path:
        path = self.root / name
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", graph, "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
        return path

    def test_first_frame_skips_the_loading_screen(self) -> None:
        clip = self.lavfi("load.mp4", "color=black:s=320x180:r=10:d=2[a];testsrc=s=320x180:r=10:d=2[b];[a][b]concat")
        self.assertEqual(video.first_frame(clip), 2.0)

    def test_first_frame_fails_on_blank_video(self) -> None:
        blank = self.lavfi("blank.mp4", "color=black:s=320x180:r=10:d=2")
        with self.assertRaises(video.NoFrameFound):
            video.first_frame(blank)
        proc = subprocess.run([sys.executable, "-B", str(REPO_ROOT / "tools" / "art_local" / "video.py"), "first-frame", str(blank)],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual((proc.returncode, proc.stdout), (1, ""))
        self.assertIn("NoFrameFound", proc.stderr)

    def test_urls_and_missing_files_refused(self) -> None:
        for path in ("http://127.0.0.1:9/a.mp4", self.root / "gone.mp4"):
            with self.subTest(path), self.assertRaisesRegex(video.VideoError, "no such file"):
                video.probe(path)
        playlist = self.root / "list.m3u8"
        playlist.write_text("#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttp://127.0.0.1:9/a.ts\n#EXT-X-ENDLIST\n", encoding="utf-8")
        with self.assertRaises(video.VideoError):
            video.probe(playlist)

    def test_compile_trailer(self) -> None:
        self.lavfi("clip.mp4", "testsrc=s=320x240:r=30:d=3")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=6", str(self.root / "music.wav")], check=True, timeout=60)
        edit = {
            "size": [320, 180], "fps": 30, "music": {"path": "music.wav"},
            "segments": [
                {"card": {"title": "Your Game", "sub": "Descend"}, "dur": 1},
                {"clip": "clip.mp4", "in": 0.5, "dur": 1.5, "title": "Climb"},
                {"clip": "clip.mp4", "dur": 1, "speed": 2.5, "fill": "pad", "transition": {"type": "cut"}},
            ],
        }
        path, out = self.root / "edit.json", self.root / "trailer.mp4"
        path.write_text(json.dumps(edit), encoding="utf-8")
        self.assertEqual(video.compile_edit(path, out)["duration"], 3.2)
        info = video.probe(out)
        self.assertEqual((info["width"], info["height"], info["fps"], info["audio"]), (320, 180, 30, True))
        self.assertAlmostEqual(info["duration"], 3.2, delta=0.07)
        with self.assertRaisesRegex(video.VideoError, "already exists"):
            video.compile_edit(path, out)
        for change, reason in (
            ({"watermark": {}}, "unknown keys"),
            ({"segments": []}, "no segments"),
            ({"segments": [{"clip": "clip.mp4", "in": 2, "dur": 5}]}, "past the end"),
            ({"size": [321, 180]}, "even"),
            ({"segments": [{"clip": "clip.mp4", "dur": 1}, {"clip": "clip.mp4", "dur": 0.2}]}, "longer than"),
        ):
            with self.subTest(reason), self.assertRaisesRegex(video.VideoError, reason):
                path.write_text(json.dumps(edit | change), encoding="utf-8")
                video.compile_edit(path, self.root / "bad.mp4")
        self.assertFalse((self.root / "bad.mp4").exists())


if __name__ == "__main__":
    unittest.main()
