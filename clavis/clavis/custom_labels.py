"""Libellés personnalisés pour des contrôles sans binding côté jeu.

Certains boutons servent à des fonctions hors-jeu (TeamSpeak, Discord, ARIA...)
que Star Citizen ne connaît évidemment pas — CLAVIS ne peut pas les deviner à
partir du profil. L'utilisateur les assigne manuellement (depuis le bouton
"+" du widget iCUE, cf. `icue-widget/`), CLAVIS les persiste ici en JSON local
et les réutilise pour les appuis suivants tant que le contrôle physique reste
sans binding dans le jeu.
"""

from __future__ import annotations

import json
from pathlib import Path
from threading import Lock


class CustomLabelStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()
        self._labels: dict[str, str] = {}
        self._load()

    @staticmethod
    def _key(device_key: str, kind: str, index: int, direction: str | None) -> str:
        return f"{device_key}:{kind}:{index}:{direction or ''}"

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            self._labels = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._labels = {}  # fichier corrompu/absent : dégradation propre

    def get(self, device_key: str, kind: str, index: int, direction: str | None) -> str | None:
        return self._labels.get(self._key(device_key, kind, index, direction))

    def set(self, device_key: str, kind: str, index: int, direction: str | None, text: str) -> None:
        key = self._key(device_key, kind, index, direction)
        with self._lock:
            if text:
                self._labels[key] = text
            else:
                self._labels.pop(key, None)  # texte vide = efface l'assignation
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._labels, indent=2, ensure_ascii=False), encoding="utf-8")
