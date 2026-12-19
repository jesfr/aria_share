"""
Configuration pytest ARIA.

SECURITE : pydirectinput est remplacé par un stub qui lève RuntimeError —
aucun test ne peut envoyer de touche dans la fenêtre active (INTERDIT absolu
du protocole). Le stub est installé AVANT tout import de core.*.
"""
import sys
import types
from pathlib import Path

import pytest

# Racine projet importable (tests/ est un sous-dossier)
sys.path.insert(0, str(Path(__file__).parent.parent))

FIXTURES = Path(__file__).parent / "fixtures"


def _forbidden(*args, **kwargs):
    raise RuntimeError("pydirectinput est INTERDIT pendant les tests (protocole PLAN.md)")


_stub = types.ModuleType("pydirectinput")
for _fn in ("press", "keyDown", "keyUp", "write", "typewrite", "moveTo",
            "click", "hotkey", "mouseDown", "mouseUp"):
    setattr(_stub, _fn, _forbidden)
_stub.FAILSAFE = False
_stub.PAUSE = 0.0
sys.modules.setdefault("pydirectinput", _stub)

# pyautogui envoie aussi de vraies touches (message en chat du jeu, commandes)
_gui = types.ModuleType("pyautogui")
for _fn in ("press", "keyDown", "keyUp", "write", "typewrite", "hotkey", "moveTo",
            "click", "mouseDown", "mouseUp", "scroll"):
    setattr(_gui, _fn, _forbidden)
_gui.FAILSAFE = False
_gui.PAUSE = 0.0
sys.modules.setdefault("pyautogui", _gui)

# core/sc_bindings.py appelle aussi Windows directement : bloqué à la source
if sys.platform == "win32":
    import ctypes
    for _fn in ("SendInput", "keybd_event", "mouse_event"):
        setattr(ctypes.windll.user32, _fn, _forbidden)


@pytest.fixture(autouse=True)
def _no_real_api_keys(monkeypatch):
    """Aucun test n'appelle un vrai service, meme si le .env contient des cles."""
    from core import api_keys
    for key in api_keys.KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture(autouse=True)
def _isolated_usage_file(tmp_path, monkeypatch):
    """Aucun test n'ecrit dans le vrai data/usage.json (compteur de cout).
    Bug reel (session AR) : les tests de transcription avec un faux client Groq
    appellent voice.transcribe() -> usage.record_groq(), et ajoutaient de
    fausses transcriptions au compteur de l'utilisateur."""
    import core.usage as usage
    monkeypatch.setattr(usage, "_FILE", tmp_path / "usage.json")


@pytest.fixture
def gamelog_state():
    """gamelog_watcher avec état snapshot/restauré (module-level global)."""
    import core.gamelog_watcher as gw
    import copy
    saved = copy.deepcopy(gw._state)
    gw._reset_session()
    gw._state["log_path"] = None
    yield gw
    gw._state.clear()
    gw._state.update(saved)
