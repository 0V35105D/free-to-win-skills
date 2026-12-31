"""Class-1 paid media router (stdlib-only): offline quotes, user-terminal submits, hash-chained ledger."""

from __future__ import annotations

import hashlib
import json
from typing import Any


class Refused(Exception):
    """A fail-closed refusal: nothing was sent and nothing was spent."""


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def sha256_hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()
