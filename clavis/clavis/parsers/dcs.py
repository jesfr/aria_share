"""Parser DCS World (§5.1, confiance ⚠️ structure `diff` à vérifier) — prévu en P2.

Fichiers : `Saved Games\\DCS[.openbeta]\\Config\\Input\\<Appareil>\\joystick\\<Device {GUID}>.diff.lua`
à fusionner avec les défauts de `<DCS>\\Mods\\aircraft\\<A>\\Input\\...\\default.lua`
(§5.2 : deux couches à fusionner). Nomenclature attendue : `JOY_BTN5`, `JOY_BTN_POV1_U`, `JOY_RZ`.

Le profil dépend de l'appareil piloté, pas seulement du jeu (§8) — sélection
manuelle en v1.

Ne pas implémenter avant d'avoir de vrais fichiers dans `samples/dcs/`.
"""

from __future__ import annotations

from clavis.parsers.base import ProfileRef
from clavis.core.models import Profile

game_id = "dcs_world"


def detect_profiles() -> list[ProfileRef]:
    raise NotImplementedError("Parser DCS World : en attente d'échantillons réels (samples/dcs/)")


def parse(ref: ProfileRef) -> Profile:
    raise NotImplementedError("Parser DCS World : en attente d'échantillons réels (samples/dcs/)")
