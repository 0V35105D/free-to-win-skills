"""Paid audio is named but not wired: no verified price means no quote."""

from __future__ import annotations

from media_router import Refused
from media_router.providers import Operation, Provider


class AudioStub(Provider):
    operations = {"text-to-audio": Operation("audio", ".mp3", (1, 5_000))}

    def __init__(self, name: str) -> None:
        self.name = name

    def params(self, operation, model):
        raise Refused(f"{self.name} audio is not implemented: it has no verified price or API contract")
