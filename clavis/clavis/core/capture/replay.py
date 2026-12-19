"""Harnais de rejeu (§10) : rejoue un flux HID enregistré, sans matériel.

Format du fichier : un HidEvent JSON par ligne (JSON Lines), horodatage `ts` en
secondes epoch. Les événements sont rejoués en respectant les écarts de temps
d'origine (accéléré par `speed`), ou instantanément si `speed=0`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

from clavis.core.capture.base import CaptureBackend
from clavis.core.models import HidEvent


class ReplayCaptureBackend(CaptureBackend):
    def __init__(self, replay_file: str | Path, speed: float = 1.0) -> None:
        self._path = Path(replay_file)
        self._speed = speed
        self._closed = False

    async def events(self) -> AsyncIterator[HidEvent]:
        with self._path.open("r", encoding="utf-8") as fh:
            lines = [line for line in fh if line.strip()]

        prev_ts: float | None = None
        for line in lines:
            if self._closed:
                return
            record = json.loads(line)
            event = HidEvent.model_validate(record)
            if self._speed > 0 and prev_ts is not None:
                delay = max(0.0, (event.ts - prev_ts) / self._speed)
                if delay:
                    await asyncio.sleep(delay)
            prev_ts = event.ts
            yield event

    async def close(self) -> None:
        self._closed = True
