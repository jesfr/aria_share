"""Résolution ControlEvent → bindings du profil actif (§3, §5, §6).

Non implémenté en P0 : aucun parser de jeu n'existe encore (P1 = Star Citizen).
L'index de résolution prévu par la spec :
`dict[(device_key, kind, index, direction), list[Binding]]`, plus un index
secondaire par jeu de modificateurs actifs.
"""

from __future__ import annotations

from clavis.core.models import Binding, ControlEvent, Profile


class Resolver:
    def __init__(self) -> None:
        self._profile: Profile | None = None
        self._index: dict[tuple[str, str, int, str | None], list[Binding]] = {}

    def load_profile(self, profile: Profile) -> None:
        self._profile = profile
        self._index = {}
        for binding in profile.bindings:
            c = binding.control
            key = (c.device_key, c.kind, c.index, c.direction)
            self._index.setdefault(key, []).append(binding)

    def resolve(self, event: ControlEvent) -> list[Binding]:
        if self._profile is None:
            return []
        key = (event.device_key, event.kind, event.index, event.direction)
        return self._index.get(key, [])
