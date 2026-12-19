"""Parser Elite Dangerous (§5.1, confiance ⚠️ schéma exact à vérifier) — prévu en P2.

Fichiers : `%LOCALAPPDATA%\\Frontier Developments\\Elite Dangerous\\Options\\Bindings\\*.binds`
(+ `StartPreset.start` pour le preset actif). Nomenclature attendue : `Joy_1`..`Joy_128`,
`Joy_POV1Up`, `Joy_RZAxis`.

Ne pas implémenter avant d'avoir de vrais fichiers dans `samples/elite/`.
"""

from __future__ import annotations

from clavis.parsers.base import ProfileRef
from clavis.core.models import Profile

game_id = "elite_dangerous"


def detect_profiles() -> list[ProfileRef]:
    raise NotImplementedError("Parser Elite Dangerous : en attente d'échantillons réels (samples/elite/)")


def parse(ref: ProfileRef) -> Profile:
    raise NotImplementedError("Parser Elite Dangerous : en attente d'échantillons réels (samples/elite/)")
