"""Subscription-quota vendor CLIs, counted in calls instead of dollars."""

from __future__ import annotations

import shutil
import subprocess

from media_router import Refused
from media_router.providers import Ambiguous, Job, Operation, Provider, Rejected, Result

# With a paid key in its environment a vendor CLI can bill the API instead of the subscription.
PAID_KEY_MARKERS = ("API_KEY", "FAL_KEY", "ACCESS_TOKEN")


class CodexCli(Provider):
    name = "codex"
    operations = {"text-to-image": Operation("image", ".png", (1, 8_000))}

    def check_ready(self, environ):
        if not shutil.which("codex", path=environ.get("PATH", "")):
            raise Refused("the 'codex' CLI is not on PATH")
        return ""

    def execute(self, job: Job) -> Result:
        out = job.out_dir / f"take-{job.take}.png"
        env = {k: v for k, v in job.environ.items() if not any(m in k.upper() for m in PAID_KEY_MARKERS)}
        binary = shutil.which("codex", path=env.get("PATH", ""))
        argv = [
            binary or "codex",
            "exec",
            "--model",
            job.plan["model"],
            "--sandbox",
            "workspace-write",
            "--skip-git-repo-check",
            "--ephemeral",
            "--cd",
            str(job.out_dir),
            "-",
        ]
        text = (
            f"$imagegen Generate exactly one image and save it as {out.name} in the current directory. "
            f"Do not generate a second image. Image description:\n\n{job.prompt}\n"
        )
        try:
            done = subprocess.run(
                argv, input=text, text=True, capture_output=True, env=env, timeout=job.poll_deadline, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise Ambiguous(f"codex was stopped after {job.poll_deadline:g}s") from exc
        except OSError as exc:
            raise Rejected(f"codex did not start: {exc}") from exc
        if done.returncode != 0:
            raise Ambiguous(f"codex exited {done.returncode}: {done.stderr[-300:]}")
        if not out.is_file() or out.is_symlink():
            raise Ambiguous(f"codex finished without writing {out.name}")
        return Result(path=out)
