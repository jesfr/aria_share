"""Registre des jeux pris en charge + découverte des profils déposés par
l'utilisateur (§5.1, §15.2 : "quels fichiers de conf réels disponibles").

Convention : un dossier par jeu sous `samples/<dossier>/` (même convention que le
corpus de test des parsers, §5.1) — CLAVIS liste comme "profil disponible" tout
fichier correspondant au motif attendu déposé dans ce dossier. Un jeu sans
dossier, ou dont le dossier est vide, n'apparaît dans aucune liste — pas de bruit
pour un jeu non configuré.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from clavis.parsers import acc, assetto, dcs, elite, iracing, star_citizen


@dataclass(frozen=True)
class GameEntry:
    folder: str
    game_id: str
    label: str
    glob: str
    module: ModuleType
    implemented: bool


GAME_LIBRARY: list[GameEntry] = [
    GameEntry("star_citizen", "star_citizen", "Star Citizen", "*.xml", star_citizen, True),
    GameEntry("elite", "elite_dangerous", "Elite Dangerous", "*.binds", elite, False),
    GameEntry("dcs", "dcs_world", "DCS World", "*.lua", dcs, False),
    GameEntry("assetto", "assetto_corsa", "Assetto Corsa", "*.ini", assetto, False),
    GameEntry("acc", "acc", "Assetto Corsa Competizione", "*.json", acc, False),
    GameEntry("iracing", "iracing", "iRacing", "*.cfg", iracing, False),
]


@dataclass(frozen=True)
class DiscoveredProfile:
    game: GameEntry
    path: Path


def discover_profiles(library_dir: Path) -> list[DiscoveredProfile]:
    """Scanne `library_dir/<dossier du jeu>/` pour chaque jeu du registre."""
    found: list[DiscoveredProfile] = []
    for game in GAME_LIBRARY:
        game_dir = library_dir / game.folder
        if not game_dir.is_dir():
            continue
        for path in sorted(game_dir.glob(game.glob)):
            found.append(DiscoveredProfile(game=game, path=path))
    return found


def load_profile(discovered: DiscoveredProfile):
    if not discovered.game.implemented:
        raise NotImplementedError(
            f"Parser {discovered.game.label} non implémenté pour l'instant "
            f"(voir feuille de route, {discovered.game.folder} arrive en P2/P4)"
        )
    return discovered.game.module.load(discovered.path)
