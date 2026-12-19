"""Récupère les profils de commandes exportés depuis Star Citizen.

Le jeu les écrit dans `LIVE/user/client/0/controls/mappings/`. On copie les
nouveaux (ou plus récents) dans la bibliothèque de CLAVIS, pour que le joueur
n'ait aucun fichier à déplacer à la main. Le jeu n'est jamais modifié.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

_PATTERNS = (
    "StarCitizen/LIVE",
    "Roberts Space Industries/StarCitizen/LIVE",
    "*/StarCitizen/LIVE",
    "*/Roberts Space Industries/StarCitizen/LIVE",
)


def _fixed_drives() -> list[Path]:
    if sys.platform != "win32":
        return []
    import ctypes

    return [Path(f"{letter}:/") for letter in "CDEFGHIJKL"
            if ctypes.windll.kernel32.GetDriveTypeW(f"{letter}:\\") == 3]


def game_mapping_dirs(roots: list[Path] | None = None) -> list[Path]:
    found: list[Path] = []
    for root in _fixed_drives() if roots is None else roots:
        for pattern in _PATTERNS:
            try:
                lives = list(root.glob(pattern))
            except OSError:
                continue
            for live in lives:
                mappings = live / "user" / "client" / "0" / "controls" / "mappings"
                if mappings.is_dir() and mappings not in found:
                    found.append(mappings)
    return found


def import_game_exports(target: Path, sources: list[Path] | None = None) -> list[Path]:
    """Copie les exports XML du jeu vers `target`. Retourne les fichiers copiés."""
    copied: list[Path] = []
    for source_dir in game_mapping_dirs() if sources is None else sources:
        for source in source_dir.glob("*.xml"):
            destination = target / source.name
            try:
                if destination.exists() and destination.stat().st_mtime >= source.stat().st_mtime:
                    continue
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
            except OSError:
                continue
            copied.append(destination)
    return copied
