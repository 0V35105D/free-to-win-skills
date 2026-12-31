"""A small JSON Schema evaluator for the files in schemas/ (only the keywords they use)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from .io import InputError

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}
_KEYWORDS = {"$schema", "$id", "$defs", "$ref", "title", "description", "type", "enum", "const", "required",
             "properties", "additionalProperties", "items", "minItems", "maxItems", "minimum", "exclusiveMinimum",
             "maximum", "pattern", "minLength", "minProperties", "anyOf"}


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    return json.loads((SCHEMA_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _is(value: Any, kind: str) -> bool:
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[kind])


def errors(value: Any, schema: dict[str, Any], root: dict[str, Any], at: str = "$") -> list[str]:
    unknown = schema.keys() - _KEYWORDS
    if unknown:
        raise RuntimeError(f"schema keyword(s) not supported: {sorted(unknown)}")
    if "$ref" in schema:
        return errors(value, root["$defs"][schema["$ref"].removeprefix("#/$defs/")], root, at)
    kinds = schema.get("type")
    if kinds is not None:
        kinds = [kinds] if isinstance(kinds, str) else kinds
        if not any(_is(value, kind) for kind in kinds):
            return [f"{at}: must be {' or '.join(kinds)}"]
    out: list[str] = []
    if "const" in schema and value != schema["const"]:
        out.append(f"{at}: must be {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        out.append(f"{at}: must be one of {schema['enum']}")
    if "anyOf" in schema and all(errors(value, option, root, at) for option in schema["anyOf"]):
        out.append(f"{at}: matches none of the allowed forms")
    if isinstance(value, dict):
        out += [f"{at}: missing {key!r}" for key in schema.get("required", ()) if key not in value]
        if len(value) < schema.get("minProperties", 0):
            out.append(f"{at}: must not be empty")
        known, extra = schema.get("properties", {}), schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in known:
                out += errors(item, known[key], root, f"{at}.{key}")
            elif extra is False:
                out.append(f"{at}: unknown field {key!r}")
            elif isinstance(extra, dict):
                out += errors(item, extra, root, f"{at}.{key}")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            out.append(f"{at}: has {len(value)} items")
        if "items" in schema:
            for index, item in enumerate(value):
                out += errors(item, schema["items"], root, f"{at}[{index}]")
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            out.append(f"{at}: is too short")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{at}: {value!r} does not match {schema['pattern']}")
    elif _is(value, "number"):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            out.append(f"{at}: {value} is out of range")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            out.append(f"{at}: must be above {schema['exclusiveMinimum']}")
    return out


def validate(doc: Any, name: str) -> Any:
    """Return ``doc`` when it follows schemas/<name>.json, else raise InputError."""
    schema = load_schema(name)
    found = errors(doc, schema, schema)
    if found:
        more = f" (+{len(found) - 5} more)" if len(found) > 5 else ""
        raise InputError(f"not a valid {name}: " + "; ".join(found[:5]) + more)
    return doc
