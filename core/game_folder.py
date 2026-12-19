"""Trouve le dossier LIVE de Star Citizen quand il n'est pas à l'endroit habituel."""
from __future__ import annotations

import sys
from pathlib import Path

_PATTERNS = (
    "Program Files/Roberts Space Industries/StarCitizen/LIVE",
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


def find_live_folder(roots: list[Path] | None = None) -> Path | None:
    for pattern in _PATTERNS:
        for root in _fixed_drives() if roots is None else roots:
            try:
                for live in sorted(root.glob(pattern)):
                    if (live / "Data.p4k").is_file() or (live / "Game.log").is_file():
                        return live
            except OSError:
                continue
    return None


def fill_game_paths(cfg: dict, defaults: dict, roots: list[Path] | None = None) -> bool:
    """Remplace les chemins par défaut introuvables par ceux du jeu trouvé.
    Un chemin choisi par le joueur n'est jamais touché."""
    wanted = {"gamelog_path": "Game.log", "screenshot_folder": "screenshots"}
    stale = [k for k in wanted if cfg.get(k) == defaults[k] and not Path(cfg[k]).exists()]
    if not stale:
        return False
    live = find_live_folder(roots)
    if live is None:
        return False
    for key in stale:
        cfg[key] = str(live / wanted[key])
    return True
