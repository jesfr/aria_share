import time
import threading
import pytest
import inspect
from unittest.mock import patch, MagicMock
from core import self_destruct


def test_resolve_default_seconds_known_ships():
    assert self_destruct.resolve_default_seconds("f8c") == 20
    assert self_destruct.resolve_default_seconds("F8C Lightning") == 20
    assert self_destruct.resolve_default_seconds("polaris") == 80
    assert self_destruct.resolve_default_seconds("cutlass") == 30
    assert self_destruct.resolve_default_seconds("gladius") == 10
    assert self_destruct.resolve_default_seconds("arrow") == 10
    assert self_destruct.resolve_default_seconds("c2") == 60
    assert self_destruct.resolve_default_seconds("hercules") == 60
    assert self_destruct.resolve_default_seconds("mole") == 45
    assert self_destruct.resolve_default_seconds("javelin") == 120
    assert self_destruct.resolve_default_seconds("unknown_custom_vessel") == 30


def test_custom_duration_per_ship(monkeypatch):
    from core import config
    store = {}
    monkeypatch.setattr(config, "load", lambda: dict(store))
    monkeypatch.setattr(config, "save", store.update)

    assert self_destruct.get_ship_seconds("F8C Lightning") == 20
    assert self_destruct.set_duration("F8C Lightning", 25) is True
    assert self_destruct.get_ship_seconds("f8c lightning") == 25
    assert self_destruct.list_durations() == {"F8C Lightning": 25}
    assert self_destruct.delete_duration("F8C Lightning") is True
    assert self_destruct.get_ship_seconds("F8C Lightning") == 20
    assert self_destruct.set_duration("", 10) is False


def test_self_destruct_lifecycle():
    with patch("core.voice.speak"):
        self_destruct.cancel()
        assert not self_destruct.is_active()

        # Démarrage
        st = self_destruct.start(duration=15.0, ship="TestShip")
        assert st["active"] is True
        assert st["duration"] == 15.0
        assert st["ship"] == "TestShip"
        assert self_destruct.is_active()

        # Annulation
        cancel_st = self_destruct.cancel()
        assert cancel_st["active"] is False
        assert not self_destruct.is_active()


def test_countdown_natural_detonation_does_not_deadlock():
    """
    Bug reel corrige (session AT, trouve via data/aria.log en conditions
    reelles -- "la fin du compte a rebours fait planter ARIA") : dans
    _countdown_worker, _notify() etait appele a l'interieur d'un
    'with _lock:' deja tenu par le meme thread. _notify() -> get_status()
    refait 'with _lock:' -> interblocage garanti, uniquement sur la fin
    NATURELLE du compte a rebours (jamais sur cancel(), qui appelle deja
    _notify() hors du verrou). Le thread Qt principal de l'overlay (QTimer
    100ms -> get_status()) se gelait alors a son tour des le tick suivant --
    percu comme "ARIA plante", confirme par un silence total de 34 min dans
    aria.log pile a l'instant de detonation prevu.

    Ce test echoue par timeout sur l'ancien code (threading.Lock simple +
    _notify() dans le with) et passe sur le nouveau (RLock + _notify() sorti
    du verrou) : double protection, testee ici ensemble.
    """
    with patch("core.voice.speak"):
        self_destruct.cancel()
        assert not self_destruct.is_active()

        self_destruct.start(duration=0.3, ship="TestShip")

        # Laisse la detonation naturelle survenir (boucle 0.2s, duree 0.3s
        # -> detonation vers ~0.4s) avec une marge confortable.
        time.sleep(0.8)

        # Avant le fix, get_status() bloquerait ici indefiniment (deadlock
        # sur _lock). Appel depuis un thread separe avec timeout explicite
        # pour ne jamais figer la suite de tests entiere si la regression
        # revenait un jour.
        result = {}

        def _call():
            result["status"] = self_destruct.get_status()

        t = threading.Thread(target=_call, daemon=True)
        t.start()
        t.join(timeout=3.0)

        assert not t.is_alive(), "get_status() s'est bloque -- regression du deadlock _lock/_notify()"
        assert result["status"]["detonated"] is True
        assert result["status"]["active"] is True

        self_destruct.cancel()


@pytest.mark.anyio
async def test_ai_trigger_sc_action_self_destruct():
    from core import ai
    with patch("core.self_destruct.start") as mock_sd_start, \
         patch("core.ai.check_keyword_binding", return_value=(True, "autodestruction", "backspace")), \
         patch("core.ai.trigger_by_keyword", return_value="v_self_destruct"):
        res = await ai._execute_tool("trigger_sc_action", {"keyword": "autodestruction"}, _force=True)
        assert "autodestruction" in res.lower()
        mock_sd_start.assert_called_once()


@pytest.mark.anyio
async def test_ai_fast_path_cancel_self_destruct():
    from core import ai
    with patch("core.self_destruct.cancel") as mock_sd_cancel:
        reply = await ai.ask("annule l'autodestruction", history=[])
        assert "annulée" in reply.lower()
        mock_sd_cancel.assert_called_once()


def test_overlay_xeneon_status_and_actions():
    from ui.overlay import OverlayWindow

    status_src = inspect.getsource(OverlayWindow._xeneon_status)
    assert '"self_destruct":' in status_src

    action_src = inspect.getsource(OverlayWindow._xeneon_action)
    assert '"cancel_self_destruct"' in action_src
    assert '"start_self_destruct"' in action_src

    mock_self = MagicMock()
    with patch("core.self_destruct.cancel") as mock_cancel:
        res = OverlayWindow._xeneon_action(mock_self, "cancel_self_destruct")
        assert res == {"ok": True}
        mock_cancel.assert_called_once()

    with patch("core.self_destruct.start") as mock_start:
        res = OverlayWindow._xeneon_action(mock_self, "start_self_destruct")
        assert res == {"ok": True}
        mock_start.assert_called_once()


def test_overlay_init_ui_creates_self_destruct_widgets():
    from PyQt6.QtWidgets import QApplication
    from ui.overlay import OverlayWindow
    app = QApplication.instance() or QApplication(["pytest", "-platform", "offscreen"])
    with patch.object(OverlayWindow, "_start_services"), \
         patch("core.voice.preload_kokoro"), \
         patch("core.config.load", return_value={}):
        window = OverlayWindow()
        assert hasattr(window, "_sd_frame")
        assert window._sd_frame is not None
        assert hasattr(window, "_sd_count_lbl")
        assert hasattr(window, "_sd_cancel_btn")
        window.close()
