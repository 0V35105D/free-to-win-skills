"""Class-0 Material Maker procedural PBR pipeline, exporter, QA, recipe pool, and video ingest."""

from __future__ import annotations

EXIT_SHIP = 0
EXIT_SHIP_WITH_NOTES = 10
EXIT_NO_SHIP = 20
EXIT_CRASH = 3
EXIT_ERROR = 1
EXIT_USAGE = 2

VERDICT_BY_EXIT = {
    EXIT_SHIP: "SHIP",
    EXIT_SHIP_WITH_NOTES: "SHIP_WITH_NOTES",
    EXIT_NO_SHIP: "NO_SHIP",
}
EXIT_BY_VERDICT = {v: k for k, v in VERDICT_BY_EXIT.items()}

__all__ = [
    "EXIT_SHIP",
    "EXIT_SHIP_WITH_NOTES",
    "EXIT_NO_SHIP",
    "EXIT_CRASH",
    "EXIT_ERROR",
    "EXIT_USAGE",
    "VERDICT_BY_EXIT",
    "EXIT_BY_VERDICT",
]
