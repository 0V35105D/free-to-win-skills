"""OpenAI text-to-image. One POST per take, priced from the usage the response reports."""

from __future__ import annotations

import base64

from media_router.providers import Ambiguous, Job, Operation, Provider, Result, post_once

# Micro-dollars per token, matching the published per-million rates.
TEXT_INPUT, IMAGE_OUTPUT = 5, 30


class OpenAIImage(Provider):
    name = "openai"
    key_env = "OPENAI_API_KEY"
    base_url = "https://api.openai.com/v1"
    operations = {"text-to-image": Operation("image", ".png", (1, 32_000))}

    def params(self, operation, model):
        return {
            "quality": (("low", "medium", "high", "xhigh", "max"), "medium"),
            "size": (("1024x1024", "1536x1024", "1024x1536"), "1024x1024"),
            "background": (("opaque", "transparent"), "opaque"),
        }

    def execute(self, job: Job) -> Result:
        body = {
            "model": job.plan["model"],
            "prompt": job.prompt,
            "n": 1,
            "output_format": "png",
            **job.plan["params"],
        }
        reply = post_once(
            f"{job.base_url}/images/generations", {"Authorization": f"Bearer {job.key}"}, body, job.post_timeout
        )
        try:
            data = base64.b64decode(reply["data"][0]["b64_json"], validate=True)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise Ambiguous("response holds no decodable image") from exc
        return Result(charged=_charged(reply.get("usage")), data=data)


def _charged(usage: object) -> int | None:
    if not isinstance(usage, dict):
        return None
    tokens_in, tokens_out = usage.get("input_tokens"), usage.get("output_tokens")
    if type(tokens_in) is not int or type(tokens_out) is not int or tokens_in < 0 or tokens_out <= 0:
        return None
    # This route sends text only, so all input is billed at the text rate.
    return tokens_in * TEXT_INPUT + tokens_out * IMAGE_OUTPUT
