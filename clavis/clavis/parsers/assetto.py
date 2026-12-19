"""Parser Assetto Corsa (§5.1, confiance ⚠️) — prévu en P4.

Fichier : `Documents\\Assetto Corsa\\cfg\\controls.ini`, format INI
(`[GEARUP]` → `JOY=`, `BUTTON=`), index brut sans libellé natif — dictionnaire
statique requis (§5.3).

Ne pas implémenter avant d'avoir de vrais fichiers dans `samples/assetto/`.
"""

from __future__ import annotations

from clavis.parsers.base import ProfileRef
from clavis.core.models import Profile

game_id = "assetto_corsa"


def detect_profiles() -> list[ProfileRef]:
    raise NotImplementedError("Parser Assetto Corsa : en attente d'échantillons réels (samples/assetto/)")


def parse(ref: ProfileRef) -> Profile:
    raise NotImplementedError("Parser Assetto Corsa : en attente d'échantillons réels (samples/assetto/)")
