#!/usr/bin/env python3
"""Generate images on a ComfyUI server running on this machine. Class 0: loopback only, no paid nodes.

    comfy.py status
    comfy.py image "a mossy stone wall" --checkpoint base.safetensors --models models.json --name wall
    comfy.py run workflow_api.json --models models.json --set 6.text="a red potion" --set 3.seed:=42

models.json records every model file a workflow loads, because free to run is not free to sell:
    {"base.safetensors": {"path": "/models/base.safetensors", "license": "openrail++", "commercial_use": "yes"}}
"commercial_use" is yes, no or unknown. The file is hashed, and hash and licence go into
<out>/comfy_manifest.jsonl next to the workflow and seed.

--set NODE.INPUT=value sets a string and := takes JSON; NODE is a node id or its title.

Adapted from universal-modder um/comfy.py (MIT, Copyright (c) 2026 Rehan and universal-modder contributors).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_URL = "http://127.0.0.1:8188"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
NEGATIVE = "blurry, low quality, jpeg artifacts, watermark, text, signature"
COMMERCIAL_USE = ("yes", "no", "unknown")
MODEL_FILE_RE = re.compile(r"\.(safetensors|sft|ckpt|pt|pt2|pth|bin|gguf|onnx)$", re.IGNORECASE)
PAID_CATEGORY_RE = re.compile(r"^(api node|partner)(/|$)", re.IGNORECASE)
CREDENTIAL_INPUT_RE = re.compile(r"(api_?key|auth_?token|access_?token|secret)", re.IGNORECASE)
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class ComfyError(RuntimeError):
    """Base class: anything that stops a local generation."""


class RemoteHostError(ComfyError):
    """The server address is not this machine."""


class ServerError(ComfyError):
    """ComfyUI is unreachable or answered with an error."""


class WorkflowError(ComfyError):
    """The workflow file, an override or an execution is invalid."""


class PaidNodeError(ComfyError):
    """The workflow would call a paid or remote API."""


class ModelRecordError(ComfyError):
    """A model has no explicit choice, file, hash or licence record."""


class OutputExistsError(ComfyError):
    """An output file already exists."""


class JobTimeoutError(ComfyError):
    """The job did not finish in time and was cancelled."""


# --------------------------------------------------------------------------- transport


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201
        raise RemoteHostError(f"ComfyUI redirected to {newurl}; refusing to leave this machine")


# An empty ProxyHandler ignores HTTP_PROXY, which could carry a loopback request to another host.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def base_url(url: str | None = None) -> str:
    """The server address, refused unless it is plain HTTP on this machine."""
    raw = url or os.environ.get("COMFYUI_URL") or DEFAULT_URL
    try:
        parts = urllib.parse.urlsplit(raw)
        host, port = parts.hostname, parts.port
    except ValueError as exc:
        raise RemoteHostError(f"bad ComfyUI address {raw!r}: {exc}") from exc
    if parts.scheme != "http" or host not in LOOPBACK_HOSTS or parts.username or parts.path.strip("/") or parts.query:
        raise RemoteHostError(f"{raw!r} is not a local ComfyUI address; use http://127.0.0.1:PORT, localhost or [::1]")
    return f"http://{f'[{host}]' if ':' in host else host}:{port or 8188}"


def _describe(err: dict[str, Any]) -> str:
    """ComfyUI's validation error (top-level error + node_errors), one line per problem."""
    lines = []
    top = err.get("error")
    if isinstance(top, dict):
        lines.append(" ".join(x for x in (top.get("message"), top.get("details")) if x))
    elif top:
        lines.append(str(top))
    for node, info in (err.get("node_errors") or {}).items():
        for item in info.get("errors", []):
            lines.append(f"node {node} ({info.get('class_type', '?')}): {item.get('message', '')}: {item.get('details', '')}".rstrip(": "))
    return "\n  ".join(lines) or json.dumps(err)[:1500]


def _request(base: str, path: str, body: Any = None, raw: bool = False, timeout: float = 60) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(base + path, data=data, headers=headers)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            payload = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        try:
            err = json.loads(detail)
        except ValueError:
            err = None
        if path == "/prompt" and isinstance(err, dict) and (err.get("error") or err.get("node_errors")):
            raise WorkflowError("ComfyUI rejected the workflow:\n  " + _describe(err)) from exc
        raise ServerError(f"ComfyUI {path.split('?')[0]} answered HTTP {exc.code}: {detail[:500]}") from exc
    except OSError as exc:  # URLError and socket timeouts
        raise ServerError(f"no answer from ComfyUI at {base} ({exc}); start it, or pass --url") from exc
    if raw:
        return payload
    try:
        return json.loads(payload) if payload else {}
    except ValueError as exc:
        raise ServerError(f"ComfyUI {path.split('?')[0]} did not answer with JSON") from exc


def status(base: str) -> dict[str, Any]:
    stats = _request(base, "/system_stats")
    system = stats.get("system", {})
    return {
        "url": base,
        "version": system.get("comfyui_version"),
        "devices": [f"{d.get('name')} ({d.get('type')})" for d in stats.get("devices", [])],
        "checkpoints": _request(base, "/models/checkpoints"),
    }


# --------------------------------------------------------------------------- workflows


def txt2img(prompt: str, checkpoint: str, negative: str = NEGATIVE, width: int = 1024, height: int = 1024, steps: int = 25,
            cfg: float = 7.0, seed: int = 0, sampler: str = "euler", scheduler: str = "normal", n: int = 1) -> dict[str, Any]:
    """ComfyUI's default text-to-image graph in API format (SD 1.5 and SDXL checkpoints)."""
    if not checkpoint:
        raise ModelRecordError("name a checkpoint; none is chosen for you")
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": n}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "3": {"class_type": "KSampler", "inputs": {
            "seed": seed, "steps": steps, "cfg": cfg, "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
            "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "art_local", "images": ["8", 0]}},
    }


def load_workflow(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    try:
        wf = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"cannot read workflow {path}: {exc}") from exc
    if isinstance(wf, dict) and "nodes" in wf and "links" in wf:
        raise WorkflowError(f"{path} is a UI workflow; save it in ComfyUI with Export (API)")
    if isinstance(wf, dict) and isinstance(wf.get("prompt"), dict):
        wf = wf["prompt"]
    if not isinstance(wf, dict) or not wf or not all(isinstance(v, dict) and "class_type" in v for v in wf.values()):
        raise WorkflowError(f"{path} is not an API-format workflow (nodes with class_type and inputs)")
    return wf


def _node(wf: dict[str, Any], ref: str) -> str:
    if ref in wf:
        return ref
    hits = [k for k, v in wf.items() if str(v.get("_meta", {}).get("title", "")).lower() == ref.lower()]
    if len(hits) == 1:
        return hits[0]
    known = ", ".join(f"{k} ({v.get('_meta', {}).get('title') or v['class_type']})" for k, v in wf.items())
    raise WorkflowError(f"{'several nodes are' if hits else 'no node is'} called {ref!r}; nodes: {known}")


def apply_set(wf: dict[str, Any], sets: list[str]) -> dict[str, Any]:
    """Return a copy with NODE.INPUT=value (string) or NODE.INPUT:=json overrides applied."""
    wf = json.loads(json.dumps(wf))
    for item in sets:
        left, eq, value = item.partition("=")
        as_json = left.endswith(":")
        ref, dot, key = left.removesuffix(":").rpartition(".")
        if not (eq and dot and ref and key):
            raise WorkflowError(f"bad --set {item!r}: use NODE.INPUT=value or NODE.INPUT:=json")
        if as_json:
            try:
                value = json.loads(value)
            except ValueError as exc:
                raise WorkflowError(f"--set {item!r}: {value!r} is not JSON") from exc
        wf[_node(wf, ref)].setdefault("inputs", {})[key] = value
    return wf


def refuse_paid_nodes(base: str, wf: dict[str, Any]) -> None:
    """Ask the server what each node is. Unknown nodes are refused, not assumed free."""
    for node_id, node in wf.items():
        kind = str(node["class_type"])
        for key in node.get("inputs", {}):
            if CREDENTIAL_INPUT_RE.search(key):
                raise PaidNodeError(f"node {node_id} ({kind}) takes a credential ({key}); paid APIs are Class 1")
        info = _request(base, "/object_info/" + urllib.parse.quote(kind, safe="")).get(kind)
        if not isinstance(info, dict):
            raise PaidNodeError(f"node {node_id} ({kind}) is unknown to this server, so it cannot be shown to be free")
        if (
            info.get("api_node")
            or str(info.get("python_module", "")).startswith("comfy_api_nodes")
            or PAID_CATEGORY_RE.match(str(info.get("category", "")))
        ):
            raise PaidNodeError(f"node {node_id} ({kind}) is a paid API node; use the Class-1 quote flow instead")


# --------------------------------------------------------------------------- model records


def model_files(wf: dict[str, Any]) -> list[str]:
    names = {v for node in wf.values() for v in node.get("inputs", {}).values() if isinstance(v, str) and MODEL_FILE_RE.search(v)}
    return sorted(names)


def model_records(wf: dict[str, Any], models: dict[str, Any]) -> list[dict[str, str]]:
    """Hash and licence for every model file the workflow loads; refuse any that is not recorded."""
    records = []
    for name in model_files(wf):
        entry = models.get(name)
        if not isinstance(entry, dict):
            raise ModelRecordError(f"{name!r} is not in the models file; record its path, license and commercial_use")
        licence, commercial = entry.get("license"), entry.get("commercial_use")
        if not licence or commercial not in COMMERCIAL_USE:
            raise ModelRecordError(f"{name!r} needs a license and commercial_use ({'/'.join(COMMERCIAL_USE)})")
        path = Path(str(entry.get("path", ""))).expanduser()
        if not path.is_file() or path.name != re.split(r"[\\/]", name)[-1]:
            raise ModelRecordError(f"{name!r}: path must be the local file of the same name")
        with path.open("rb") as fh:
            digest = hashlib.file_digest(fh, "sha256").hexdigest()
        records.append({"name": name, "sha256": digest, "license": str(licence), "commercial_use": commercial})
    return records


def commercial_use(records: list[dict[str, str]]) -> str:
    """The weakest link decides; no recorded model means nobody knows."""
    values = {r["commercial_use"] for r in records} or {"unknown"}
    return next(v for v in ("no", "unknown", "yes") if v in values)


# --------------------------------------------------------------------------- jobs


def queue(base: str, wf: dict[str, Any]) -> str:
    res = _request(base, "/prompt", {"prompt": wf, "client_id": uuid.uuid4().hex})
    if res.get("node_errors"):
        raise WorkflowError("ComfyUI rejected the workflow:\n  " + _describe(res))
    if not res.get("prompt_id"):
        raise ServerError(f"ComfyUI did not queue the workflow: {json.dumps(res)[:500]}")
    return str(res["prompt_id"])


def cancel(base: str, prompt_id: str) -> None:
    """Drop the job if it is pending and interrupt it if it is running.

    Older servers ignore prompt_id and interrupt whatever runs, so check that it is ours first.
    """
    _request(base, "/queue", {"delete": [prompt_id]})
    running = _request(base, "/queue").get("queue_running", [])
    if any(len(item) > 1 and item[1] == prompt_id for item in running):
        _request(base, "/interrupt", {"prompt_id": prompt_id})


def wait(base: str, prompt_id: str, timeout: float = 1800, poll: float = 1.0) -> dict[str, Any]:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        history = _request(base, f"/history/{prompt_id}").get(prompt_id)
        if history:
            state = history.get("status", {})
            if state.get("status_str") == "error":
                errors = [d for kind, d in state.get("messages", []) if kind == "execution_error"]
                e = errors[0] if errors else {}
                raise WorkflowError(f"ComfyUI failed in node {e.get('node_id', '?')} ({e.get('node_type', '?')}): "
                                    f"{e.get('exception_message', 'see the ComfyUI console')}".strip())
            if state.get("completed", True):
                return history
        time.sleep(min(poll, max(0.0, end - time.monotonic())))
    raise JobTimeoutError(f"ComfyUI did not finish in {timeout:g} s; job {prompt_id} was cancelled")


def outputs(history: dict[str, Any]) -> list[dict[str, str]]:
    """Saved files in node order. Previews (type "temp") are not results."""
    files = []
    produced = history.get("outputs", {})
    for node in sorted(produced, key=lambda k: (len(k), k)):
        for items in produced[node].values():
            if isinstance(items, list):
                files += [x for x in items if isinstance(x, dict) and x.get("filename") and x.get("type") != "temp"]
    return files


def generate(base: str, wf: dict[str, Any], out: str | Path, name: str, models: dict[str, Any],
             timeout: float = 1800, poll: float = 1.0, record: dict[str, Any] | None = None) -> list[Path]:
    """Queue a workflow, wait, save every output as out/name[_N].ext and append a manifest line."""
    base = base_url(base)
    out = Path(out)
    if not NAME_RE.fullmatch(name):
        raise WorkflowError(f"bad output name {name!r}: letters, digits, dot, dash and underscore only")
    if out.is_dir():
        taken = re.compile(re.escape(name) + r"(_\d+)?\.[^.]+")
        clash = sorted(p.name for p in out.iterdir() if taken.fullmatch(p.name))
        if clash:
            raise OutputExistsError(f"{out} already has {clash}; pick another --name")
    refuse_paid_nodes(base, wf)
    records = model_records(wf, models)

    prompt_id = queue(base, wf)
    try:
        history = wait(base, prompt_id, timeout, poll)
    except (JobTimeoutError, KeyboardInterrupt):
        cancel(base, prompt_id)
        raise
    produced = outputs(history)
    if not produced:
        raise WorkflowError("the workflow saved nothing; add a SaveImage node (previews do not count)")
    out.mkdir(parents=True, exist_ok=True)
    files = []
    for i, item in enumerate(produced):
        query = urllib.parse.urlencode({"filename": item["filename"], "subfolder": item.get("subfolder", ""), "type": item.get("type", "output")})
        path = out / f"{name}{f'_{i + 1}' if i else ''}{Path(item['filename']).suffix or '.png'}"
        payload = _request(base, f"/view?{query}", raw=True, timeout=600)
        try:
            with path.open("xb") as fh:
                fh.write(payload)
        except FileExistsError as exc:
            raise OutputExistsError(f"{path} appeared while the job ran; not overwriting it") from exc
        files.append(path)
    line = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "prompt_id": prompt_id,
        "files": [{"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in files],
        "cost_usd": 0,
        "models": records,
        "commercial_use": commercial_use(records),
        **(record or {}),
        "workflow": wf,
    }
    with (out / "comfy_manifest.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")
    return files


# --------------------------------------------------------------------------- command line


def _load_models(path: str) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelRecordError(f"cannot read models file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelRecordError(f"{path} must be a JSON object keyed by model file name")
    return data


def _size(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d+)x(\d+)", text)
    if not m:
        raise argparse.ArgumentTypeError(f"{text!r} is not WIDTHxHEIGHT")
    return int(m.group(1)), int(m.group(2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "image", "run"):
        sub = commands.add_parser(name)
        sub.add_argument("--url", help=f"local ComfyUI address (default: COMFYUI_URL or {DEFAULT_URL})")
        if name == "status":
            continue
        sub.add_argument("--models", required=True, help="JSON file with path, license and commercial_use per model")
        sub.add_argument("--out", default="assets/gen")
        sub.add_argument("--name", help="output file stem")
        sub.add_argument("--timeout", type=float, default=1800, help="seconds before the job is cancelled")
        if name == "run":
            sub.add_argument("workflow")
            sub.add_argument("--set", action="append", default=[], metavar="NODE.INPUT=V")
            continue
        sub.add_argument("prompt")
        sub.add_argument("--checkpoint", required=True)
        sub.add_argument("--negative", default=NEGATIVE)
        sub.add_argument("--size", type=_size, default=(1024, 1024), metavar="WxH", help="use 512x512 for SD 1.5 checkpoints")
        sub.add_argument("--steps", type=int, default=25)
        sub.add_argument("--cfg", type=float, default=7.0)
        sub.add_argument("--seed", type=int, help="default: random, recorded in the manifest")
        sub.add_argument("--sampler", default="euler")
        sub.add_argument("--scheduler", default="normal")
        sub.add_argument("--n", type=int, default=1, help="images per batch")
    args = parser.parse_args(argv)
    try:
        base = base_url(args.url)
        if args.command == "status":
            print(json.dumps(status(base), indent=2))
            return 0
        models = _load_models(args.models)
        if args.command == "run":
            wf = apply_set(load_workflow(args.workflow), args.set)
            name = args.name or re.sub(r"[^A-Za-z0-9._-]+", "_", Path(args.workflow).stem)
            record = {"source": Path(args.workflow).name, "set": args.set}
        else:
            seed = args.seed if args.seed is not None else random.randrange(2**32)
            wf = txt2img(args.prompt, args.checkpoint, args.negative, *args.size, args.steps, args.cfg, seed,
                         args.sampler, args.scheduler, args.n)
            name = args.name or "_".join(re.sub(r"[^a-z0-9 ]", "", args.prompt.lower()).split()[:5]) or "image"
            record = {"prompt": args.prompt, "checkpoint": args.checkpoint, "seed": seed}
        for path in generate(base, wf, args.out, name, models, args.timeout, record=record):
            print(path)
    except ComfyError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
