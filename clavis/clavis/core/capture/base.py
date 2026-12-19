"""Interface abstraite de capture (§4.2 : le backend doit être interchangeable)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from clavis.core.models import HidEvent


class CaptureBackend(ABC):
    """Source d'événements HID bruts, event-driven.

    Une implémentation ne doit jamais ouvrir de handle exclusif sur un périphérique
    ni envoyer d'input (contraintes C1/C2 de la spec).
    """

    @abstractmethod
    async def events(self) -> AsyncIterator[HidEvent]:
        """Flux infini d'événements HID bruts jusqu'à `close()`."""
        raise NotImplementedError
        yield  # pragma: no cover - rend la fonction generator pour les sous-classes

    @abstractmethod
    async def close(self) -> None:
        raise NotImplementedError
