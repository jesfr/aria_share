"""Persistance des réglages interactifs (menu du plateau) entre deux sessions.

Écran cible, coin d'affichage, mise en page écran/iCUE, bascules de sortie et
profil actif sont modifiables à chaud depuis le menu ; sans ça, tout revient
aux valeurs par défaut à chaque relance de CLAVIS. Fichier JSON local, même
traitement que `custom_labels.json` (gitignored — état propre à la machine).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SettingsStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._data: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            self._data = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self._data = {}  # fichier corrompu/absent : dégradation propre

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self._save()

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
