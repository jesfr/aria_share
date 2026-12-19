"""resolve_capture_monitor() : l'index mss du moniteur de jeu change à chaque
reconnexion ou mise à jour pilote, pas sa résolution."""
import core.config as config

_GAME = {"left": 0, "top": 0, "width": 5120, "height": 1440}
_ALL = {"left": -1920, "top": -2160, "width": 7040, "height": 4320}
_OTHER = {"left": 549, "top": -2160, "width": 3840, "height": 2160}


def use(monkeypatch, **cfg):
    monkeypatch.setattr(config, "load", lambda: cfg)


def test_game_screen_is_found_by_resolution_whatever_its_index(monkeypatch):
    use(monkeypatch, capture_monitor=1, game_resolution=[5120, 1440])
    assert config.resolve_capture_monitor([_ALL, _OTHER, _OTHER, _GAME]) == 3


def test_falls_back_to_index_without_resolution_or_when_ambiguous(monkeypatch):
    use(monkeypatch, capture_monitor=2)
    assert config.resolve_capture_monitor([_ALL, _GAME, _OTHER]) == 2
    use(monkeypatch, capture_monitor=2, game_resolution=[5120, 1440])
    assert config.resolve_capture_monitor([_ALL, _GAME, _GAME]) == 2


def test_index_0_is_never_matched(monkeypatch):
    use(monkeypatch, capture_monitor=1, game_resolution=[5120, 1440])
    assert config.resolve_capture_monitor([_GAME, _GAME]) == 1
