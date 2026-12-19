"""Répartition de l'énergie (armes / boucliers / moteurs) depuis l'écran tactile.

L'API de télémétrie ne donne pas ces niveaux et ne sait pas les régler : on
envoie la touche du jeu (F5 à F8 par défaut), sur un appui du joueur, et
seulement quand Star Citizen est au premier plan -- jamais dans une autre
application."""
from __future__ import annotations

import ctypes
import sys
import threading
import time

from core import sc_bindings
from core.logger import log

_log = log("energy")

GAME_EXE = "starcitizen.exe"
HOLD_S = 0.8  # appui long : max / min dans le jeu

SYSTEMS = {"weapons": "weapons", "shields": "shields", "engines": "engine"}
OPS = {"up": ("increase", 0.05), "down": ("decrease", 0.05), "max": ("max", HOLD_S), "min": ("min", HOLD_S)}

# Deux appuis rapprochés s'enchaînent au lieu de mélanger leurs touches
_lock = threading.Lock()


def _is_game(hwnd) -> bool:
    if not hwnd:
        return False
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    try:
        import psutil
        return psutil.Process(pid.value).name().lower() == GAME_EXE
    except Exception:
        # Nom de processus illisible : on se rabat sur le titre de la fenêtre
        title = ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(wintypes.HWND(hwnd), title, 64)
        return title.value.strip() == "Star Citizen"


def _find_game_window():
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if user32.IsWindowVisible(hwnd) and _is_game(hwnd):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def focus_game() -> bool:
    """Vrai si le jeu est au premier plan, après avoir tenté de l'y remettre
    (le toucher sur le Xeneon peut lui avoir pris la main)."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    if _is_game(user32.GetForegroundWindow()):
        return True
    hwnd = _find_game_window()
    if not hwnd:
        return False
    # Windows ne laisse changer de fenêtre qu'au fil d'entrée actif
    active = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    mine = ctypes.windll.kernel32.GetCurrentThreadId()
    user32.AttachThreadInput(mine, active, True)
    try:
        user32.SetForegroundWindow(hwnd)
    finally:
        user32.AttachThreadInput(mine, active, False)
    time.sleep(0.15)
    return _is_game(user32.GetForegroundWindow())


def apply(system: str, op: str) -> dict:
    """`system` : weapons | shields | engines, `op` : up | down | max | min ;
    ou system="all", op="reset" (répartition égale)."""
    if (system, op) == ("all", "reset"):
        action, hold = "v_engineering_assignment_reset", 0.05
    elif system in SYSTEMS and op in OPS:
        suffix, hold = OPS[op]
        action = f"v_engineering_assignment_{SYSTEMS[system]}_{suffix}"
    else:
        return {"ok": False, "error": "Commande inconnue."}
    keys = sc_bindings.get_action_binding(action)
    if not keys:
        return {"ok": False, "error": "Aucune touche clavier pour cette commande."}
    with _lock:
        if not focus_game():
            _log.info(f"energie {system}/{op} refusee : le jeu n'est pas au premier plan")
            return {"ok": False, "error": "Le jeu n'est pas au premier plan."}
        sent = sc_bindings._press_keys(keys, hold_duration=hold)
    return {"ok": True} if sent else {"ok": False, "error": "La touche n'a pas pu être envoyée."}
