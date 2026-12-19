"""Parser iRacing (§5.1, confiance ❌ rétro-ingénierie requise) — prévu en P4.

Fichier : `Documents\\iRacing\\controls.cfg`, format propriétaire non documenté.
Le format exact reste à déterminer à partir d'échantillons réels avant toute
tentative de parsing.

Ne pas implémenter avant d'avoir de vrais fichiers dans `samples/iracing/`.
"""

from __future__ import annotations

from clavis.parsers.base import ProfileRef
from clavis.core.models import Profile

game_id = "iracing"


def detect_profiles() -> list[ProfileRef]:
    raise NotImplementedError("Parser iRacing : en attente d'échantillons réels (samples/iracing/)")


def parse(ref: ProfileRef) -> Profile:
    raise NotImplementedError("Parser iRacing : en attente d'échantillons réels (samples/iracing/)")
