"""Provider registry and the HTTP rules every provider shares.

Each paid POST is sent once. After it leaves, any answer that does not prove "not billed" raises
Ambiguous, and the caller keeps the full reservation. Only GETs (polls, downloads) may repeat.
"""

from __future__ import annotations

import http.client
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from media_router import Refused

TASK_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")
# Statuses that mean the request was turned away before any work was done.
NOT_BILLED = frozenset({400, 401, 402, 403, 404, 413, 415, 422, 429})
MAX_JSON_BYTES = 128 * 1024 * 1024


class Rejected(Exception):
    """The provider did no billable work for this take."""


class Ambiguous(Exception):
    """The request may have been billed; the full reservation must stay."""


class TaskFailed(Exception):
    """The provider ran the task, it failed, and `charged` micros were billed (None: unknown)."""

    def __init__(self, message: str, charged: int | None) -> None:
        super().__init__(message)
        self.charged = charged


@dataclass
class Result:
    charged: int | None = None  # None: the provider reports no cost, so charge the worst case
    data: bytes | None = None
    url: str | None = None
    path: Path | None = None


@dataclass
class Job:
    """Everything one take needs. `save_task` persists the task ID; run_task calls it before polling."""

    plan: dict[str, Any]
    prompt: str
    references: list[tuple[str, bytes]]  # (media type, bytes)
    key: str
    base_url: str
    environ: dict[str, str]
    out_dir: Path
    take: int
    save_task: Callable[[str], None]
    sleep: Callable[[float], None] = time.sleep
    post_timeout: float = 300.0
    poll_interval: float = 5.0
    poll_deadline: float = 1800.0


@dataclass(frozen=True)
class Operation:
    kind: str
    suffix: str
    prompt_chars: tuple[int, int]
    references: int = 0
    needs_mesh: bool = False


class Provider:
    name = ""
    key_env = ""
    base_url = ""
    operations: dict[str, Operation] = {}

    def params(self, operation: str, model: str) -> dict[str, tuple[Iterable[str], str]]:
        """Allowed values and the default for each parameter."""
        return {}

    def check_ready(self, environ: dict[str, str]) -> str:
        """Return the API key, or refuse before anything is reserved."""
        key = environ.get(self.key_env, "").strip()
        if not key:
            raise Refused(f"{self.key_env} is not set in this terminal")
        if not key.isascii() or not key.isprintable() or " " in key:
            raise Refused(f"{self.key_env} holds characters that cannot be part of a key")
        return key

    def execute(self, job: Job) -> Result:
        raise NotImplementedError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # urllib would resend the Authorization header to the new host


_api = urllib.request.build_opener(_NoRedirect)


def _open_json(req: urllib.request.Request, timeout: float) -> dict[str, Any]:
    with _api.open(req, timeout=timeout) as resp:
        body = json.loads(resp.read(MAX_JSON_BYTES))
    if not isinstance(body, dict):
        raise ValueError("response is not a JSON object")
    return body


def _error_text(exc: urllib.error.HTTPError) -> str:
    try:
        return exc.read(2000).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException):
        return ""


def post_once(url: str, headers: dict[str, str], body: dict[str, Any], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "media-router/1", **headers},
        method="POST",
    )
    try:
        return _open_json(req, timeout)
    except urllib.error.HTTPError as exc:
        text = _error_text(exc)
        message = f"HTTP {exc.code}: {text[:300]}"
        # Moderation can stop an image after it was generated, so that 400 proves nothing about billing.
        if exc.code in NOT_BILLED and "moderation" not in text.lower():
            raise Rejected(message) from exc
        raise Ambiguous(message) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (ConnectionRefusedError, socket.gaierror, ssl.SSLCertVerificationError)):
            raise Rejected(f"never connected: {exc.reason}") from exc
        raise Ambiguous(f"no usable answer after sending: {exc.reason}") from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise Ambiguous(f"no usable answer after sending: {type(exc).__name__}: {exc}") from exc


def get_json(url: str, headers: dict[str, str], timeout: float = 60.0) -> dict[str, Any] | None:
    """One poll. None means "ask again"; a definite refusal is Ambiguous because the task still exists."""
    req = urllib.request.Request(url, headers={"User-Agent": "media-router/1", **headers})
    try:
        return _open_json(req, timeout)
    except urllib.error.HTTPError as exc:
        if exc.code >= 500 or exc.code in (408, 429):
            return None
        raise Ambiguous(f"poll failed with HTTP {exc.code}: {_error_text(exc)[:300]}") from exc
    except (OSError, http.client.HTTPException, ValueError):
        return None


def run_task(
    job: Job,
    *,
    create_url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    id_field: str,
    poll_url: Callable[[str], str],
    finished: Callable[[dict[str, Any]], bool],
) -> tuple[str, dict[str, Any]]:
    """Create once, persist the task ID, then poll until the task ends or the deadline passes."""
    created = post_once(create_url, headers, body, job.post_timeout)
    task_id = created.get(id_field)
    if not isinstance(task_id, str) or not TASK_ID_RE.fullmatch(task_id):
        raise Ambiguous(f"create response has no usable {id_field!r}")
    job.save_task(task_id)
    deadline = time.monotonic() + job.poll_deadline
    while time.monotonic() < deadline:
        state = get_json(poll_url(task_id), headers)
        if state is not None and finished(state):
            return task_id, state
        job.sleep(job.poll_interval)
    raise Ambiguous(f"task {task_id} did not finish within {job.poll_deadline:g}s; check the provider dashboard")


def get(name: str) -> Provider:
    from media_router.providers import audio_stub, image2d, meshy_v2, vendor_cli, video

    if name == "auto":
        raise Refused("provider 'auto' is not allowed: name one provider, so the price you approve is the one you pay")
    registry = {
        p.name: p
        for p in (
            image2d.OpenAIImage(),
            video.FalVideo(),
            meshy_v2.MeshyV2(),
            vendor_cli.CodexCli(),
            audio_stub.AudioStub("elevenlabs"),
            audio_stub.AudioStub("suno"),
        )
    }
    if name not in registry:
        raise Refused(f"unknown provider {name!r}; choose one of {', '.join(sorted(registry))}")
    return registry[name]
