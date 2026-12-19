"""Répartition de l'énergie depuis l'écran tactile. Aucune touche réelle :
l'envoi et la recherche de la fenêtre du jeu sont remplacés."""
import pytest

from core import energy, sc_bindings


@pytest.fixture
def sent(monkeypatch):
    keys = []
    monkeypatch.setattr(sc_bindings, "load_bindings", lambda: {})
    monkeypatch.setattr(sc_bindings, "_press_keys",
                        lambda k, hold_duration=0.05: keys.append((sorted(k), hold_duration)) or True)
    monkeypatch.setattr(energy, "focus_game", lambda: True)
    return keys


@pytest.mark.parametrize("system,op,keys,hold", [
    ("weapons", "up", ["f5"], 0.05),
    ("weapons", "down", ["f5", "lalt"], 0.05),
    ("engines", "max", ["f6"], energy.HOLD_S),
    ("engines", "min", ["f6", "lalt"], energy.HOLD_S),
    ("shields", "up", ["f7"], 0.05),
    ("all", "reset", ["f8"], 0.05),
])
def test_each_button_sends_the_game_key(sent, system, op, keys, hold):
    assert energy.apply(system, op) == {"ok": True}
    assert sent == [(keys, hold)]


def test_nothing_is_sent_when_the_game_is_not_in_front(sent, monkeypatch):
    monkeypatch.setattr(energy, "focus_game", lambda: False)
    result = energy.apply("shields", "max")
    assert not result["ok"] and "premier plan" in result["error"]
    assert sent == []


@pytest.mark.parametrize("system,op", [("lights", "up"), ("weapons", "reset"), ("all", "max"), ("", "")])
def test_unknown_commands_send_nothing(sent, system, op):
    assert not energy.apply(system, op)["ok"]
    assert sent == []


def test_player_rebinding_wins(sent, monkeypatch):
    monkeypatch.setattr(sc_bindings, "load_bindings",
                        lambda: {"v_engineering_assignment_weapons_increase": {"keys": ["np_1"]}})
    assert energy.apply("weapons", "up")["ok"]
    assert sent == [(["np_1"], 0.05)]


def test_widget_has_the_twelve_buttons_and_reset():
    from pathlib import Path
    html = Path("xeneon_widget", "index.html").read_text(encoding="utf-8")
    for system in ("weapons", "shields", "engines"):
        assert f'data-system="{system}"' in html
    for op in ("min", "down", "up", "max"):
        assert html.count(f'data-op="{op}"') == 3
    assert 'data-op="reset"' in html
    assert "'/action/energy/'" in html
