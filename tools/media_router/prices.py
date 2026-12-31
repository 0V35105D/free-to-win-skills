"""Dated, pinned price table. Unknown, stale, or unpinned means refused, never "free".

USD amounts are integer micro-dollars (1_000_000 = $1). Quota-backed CLIs are priced in calls.
To refresh: re-check every source page, edit the rows, then move PRICE_TABLE["date"].
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from media_router import Refused

CENT = 10_000

# Meshy sells credits in packs and publishes no per-credit rate. This is the dearest pack found
# (80 credits for $5, from a secondary source), so it over-reserves for subscribers.
MESHY_CREDIT = 62_500

_OPENAI_IMAGE = {
    # Published output-token estimates at $30 per million tokens.
    "low|1024x1024": 5_880,
    "low|1536x1024": 4_740,
    "low|1024x1536": 4_740,
    "medium|1024x1024": 13_170,
    "medium|1536x1024": 10_290,
    "medium|1024x1536": 10_290,
    "high|1024x1024": 52_680,
    "high|1536x1024": 41_160,
    "high|1024x1536": 41_160,
    "xhigh|1024x1024": 93_660,
    "xhigh|1536x1024": 73_770,
    "xhigh|1024x1536": 73_770,
    "max|1024x1024": 210_720,
    "max|1536x1024": 164_640,
    "max|1024x1536": 164_640,
}


def _openai(model: str) -> dict[str, Any]:
    return {
        "provider": "openai",
        "model": model,
        "tier": "standard",
        "operation": "text-to-image",
        "unit": "usd_micros",
        "key": ["quality", "size"],
        "per_take": _OPENAI_IMAGE,
        # $5 per million text tokens; a token is never shorter than one UTF-8 byte.
        "per_prompt_byte": 5,
    }


def _meshy(model: str, operation: str, credits: dict[str, int], key: list[str]) -> dict[str, Any]:
    return {
        "provider": "meshy",
        "model": model,
        "tier": "standard",
        "operation": operation,
        "unit": "usd_micros",
        "key": key,
        "per_take": {k: c * MESHY_CREDIT for k, c in credits.items()},
    }


PRICE_TABLE: dict[str, Any] = {
    "date": "2026-12-26",
    "max_age_days": 30,
    "sources": {
        "openai": "https://developers.openai.com/api/docs/guides/image-generation (Calculating costs)",
        "fal": "https://fal.ai/models/fal-ai/kling-video/v2.6/pro/image-to-video",
        "meshy": "https://docs.meshy.ai/en/api/pricing (credits); per-credit USD is an upper estimate",
        "codex": "https://developers.openai.com/codex/image-generation (subscription quota, counted in calls)",
    },
    "rows": [
        _openai("gpt-image-2.5-sunburst-2026-09-08"),
        _openai("gpt-image-2.5-flare-2026-09-08"),
        {
            "provider": "fal",
            "model": "fal-ai/kling-video/v2.6/pro/image-to-video",
            "tier": "standard",
            "operation": "image-to-video",
            "unit": "usd_micros",
            "key": ["generate_audio", "duration"],
            "per_take": {"false|5": 350_000, "false|10": 700_000, "true|5": 700_000, "true|10": 1_400_000},
        },
        _meshy("meshy-7.5", "text-to-3d", {"": 20}, []),
        _meshy("meshy-7.5", "image-to-3d", {"": 20}, []),
        _meshy("meshy-t2.5", "text-to-3d", {"": 5}, []),
        _meshy("meshy-t2.5", "image-to-3d", {"": 5}, []),
        _meshy("meshy-7", "retexture", {"2k": 10, "4k": 10, "8k": 15}, ["texture_resolution"]),
        {
            "provider": "codex",
            "model": "gpt-6.2-sol",
            "tier": "standard",
            "operation": "text-to-image",
            "unit": "calls",
            "key": [],
            "per_take": {"": 1},
        },
    ],
}


def check_fresh(now: datetime, table: dict[str, Any]) -> None:
    age = (now.date() - date.fromisoformat(table["date"])).days
    # One day of slack covers time zones; a table dated further ahead means a wrong clock or date.
    if age < -1 or age > table["max_age_days"]:
        raise Refused(
            f"price table dated {table['date']} is stale ({age} days old, max {table['max_age_days']}); "
            "re-check the provider price pages and update tools/media_router/prices.py"
        )


def find_row(table: dict[str, Any], provider: str, model: str, tier: str, operation: str) -> dict[str, Any]:
    if "latest" in model.lower():
        raise Refused(f"model {model!r} is not pinned; name an exact model from the price table")
    for row in table["rows"]:
        if (row["provider"], row["model"], row["tier"], row["operation"]) == (provider, model, tier, operation):
            return row
    raise Refused(f"no price for {provider} {model!r} tier {tier!r} operation {operation!r}; refusing unpriced work")


def worst_case(
    table: dict[str, Any],
    now: datetime,
    *,
    provider: str,
    model: str,
    tier: str,
    operation: str,
    params: dict[str, str],
    prompt: str,
    takes: int,
) -> tuple[str, int]:
    """Return (unit, amount) for the whole quote, or refuse."""
    check_fresh(now, table)
    row = find_row(table, provider, model, tier, operation)
    key = "|".join(str(params.get(k)) for k in row["key"])
    per_take = row["per_take"].get(key)
    if type(per_take) is not int or per_take <= 0:
        raise Refused(f"no price for {provider} {model!r} with {dict(zip(row['key'], key.split('|')))}")
    per_take += row.get("per_prompt_byte", 0) * len(prompt.encode("utf-8"))
    if row["unit"] == "usd_micros":
        per_take = -(-per_take // CENT) * CENT  # round each take up to a whole cent
    return row["unit"], per_take * takes


def show(unit: str, amount: int) -> str:
    if unit == "calls":
        return f"{amount} call{'' if amount == 1 else 's'}"
    text = f"{amount // 1_000_000}.{amount % 1_000_000:06d}"
    return "$" + (text[:-4] if text.endswith("0000") else text)
