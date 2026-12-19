"""Parser Assetto Corsa Competizione (§5.1, confiance ⚠️) — prévu en P4.

Fichier : `Documents\\Assetto Corsa Competizione\\Config\\controls.json`, JSON,
index brut sans libellé natif — dictionnaire statique requis (§5.3).

Ne pas implémenter avant d'avoir de vrais fichiers dans `samples/acc/`.
"""

from __future__ import annotations

from clavis.parsers.base import ProfileRef
from clavis.core.models import Profile

game_id = "acc"


def detect_profiles() -> list[ProfileRef]:
    raise NotImplementedError("Parser ACC : en attente d'échantillons réels (samples/acc/)")


def parse(ref: ProfileRef) -> Profile:
    raise NotImplementedError("Parser ACC : en attente d'échantillons réels (samples/acc/)")
