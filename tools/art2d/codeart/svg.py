"""Self-contained SVG to pixels, when the optional resvg-py package is installed."""
from __future__ import annotations

import re

import numpy as np

from ..core.io import InputError, decode_rgba

_OUTSIDE = re.compile(r"<!DOCTYPE|<!ENTITY|<\s*(?:\w+:)?(?:image|script|foreignObject)\b|@import"
                      r"|(?:href|src)\s*=\s*[\"'](?!#)|url\(\s*[\"']?(?!#)", re.IGNORECASE)


def render_svg(text: str, width: int) -> np.ndarray:
    found = _OUTSIDE.search(text)
    if found:
        raise InputError(f"SVG must be self-contained; remove {found.group(0)!r}")
    try:
        import resvg_py
    except ImportError:
        raise InputError("SVG input needs the optional resvg-py package (uv group art2d); "
                         "PixelSpec needs nothing extra") from None
    return decode_rgba(bytes(resvg_py.svg_to_bytes(svg_string=text, width=width)), "svg")
