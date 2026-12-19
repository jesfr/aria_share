"""
resolve_keyword() -- resout un mot-cle SANS executer, separe de
trigger_by_keyword() (session AM, revue externe) pour que core/ai.py
puisse verifier si l'ACTION RESOLUE est dangereuse avant tout appui de
touche, pas seulement la phrase brute de l'utilisateur.
"""
import pytest

import core.sc_bindings as sb


@pytest.fixture
def keywords(monkeypatch):
    data = {
        "vision nocturne": "v_light_amplification_toggle",
        "sortie d'urgence": "v_eject",
        "autodestruction": {"type": "hold_key", "key": "backspace", "duration": 2.0},
    }
    monkeypatch.setattr(sb, "load_keywords", lambda: data)
    return data


def test_resolve_exact_match(keywords):
    assert sb.resolve_keyword("vision nocturne") == ("vision nocturne", "v_light_amplification_toggle")


def test_resolve_accent_insensitive(keywords):
    assert sb.resolve_keyword("sortie d urgence") == ("sortie d'urgence", "v_eject")


def test_resolve_substring(keywords):
    kw, value = sb.resolve_keyword("active la vision nocturne stp")
    assert kw == "vision nocturne"
    assert value == "v_light_amplification_toggle"


def test_resolve_dict_value_returned_as_is(keywords):
    kw, value = sb.resolve_keyword("autodestruction")
    assert kw == "autodestruction"
    assert value == {"type": "hold_key", "key": "backspace", "duration": 2.0}


def test_resolve_no_match_returns_none(keywords):
    assert sb.resolve_keyword("zzz introuvable") is None


def test_resolve_empty_keywords_returns_none(monkeypatch):
    monkeypatch.setattr(sb, "load_keywords", lambda: {})
    assert sb.resolve_keyword("vision nocturne") is None


def test_resolve_does_not_execute(keywords, monkeypatch):
    """resolve_keyword() ne doit jamais presser de touche -- seule
    trigger_by_keyword() execute reellement."""
    called = []
    monkeypatch.setattr(sb, "_execute_keyword_value", lambda kw, v: called.append((kw, v)))
    sb.resolve_keyword("sortie d'urgence")
    assert called == []


def test_trigger_by_keyword_still_executes(keywords, monkeypatch):
    """trigger_by_keyword() garde son comportement : resout PUIS execute."""
    called = []
    monkeypatch.setattr(sb, "_execute_keyword_value",
                         lambda kw, v: called.append((kw, v)) or "executed")
    result = sb.trigger_by_keyword("sortie d'urgence")
    assert called == [("sortie d'urgence", "v_eject")]
    assert result == "executed"


def test_trigger_by_keyword_no_match_returns_none(keywords, monkeypatch):
    called = []
    monkeypatch.setattr(sb, "_execute_keyword_value", lambda kw, v: called.append((kw, v)))
    assert sb.trigger_by_keyword("zzz introuvable") is None
    assert called == []


def test_execute_keyword_value_unbound_returns_none(monkeypatch):
    """Quand trigger_action renvoie False (action sans touche), _execute_keyword_value doit renvoyer None."""
    monkeypatch.setattr(sb, "trigger_action", lambda act: False)
    assert sb._execute_keyword_value("test", "v_unbound_action") is None


def test_execute_keyword_value_bound_returns_action(monkeypatch):
    """Quand trigger_action renvoie True (action avec touche pressée), _execute_keyword_value renvoie l'action."""
    monkeypatch.setattr(sb, "trigger_action", lambda act: True)
    assert sb._execute_keyword_value("test", "v_bound_action") == "v_bound_action"


def test_get_action_binding_user_priority(monkeypatch):
    monkeypatch.setattr(sb, "load_bindings", lambda: {"v_test": {"keys": ["x"]}})
    monkeypatch.setattr(sb, "load_all_actions", lambda: {"v_test": {"bindings": [{"device": "keyboard", "input": "y"}]}})
    assert sb.get_action_binding("v_test") == ["x"]


def test_get_action_binding_fallback_all_actions(monkeypatch):
    monkeypatch.setattr(sb, "load_bindings", lambda: {})
    monkeypatch.setattr(sb, "load_all_actions", lambda: {"v_test": {"bindings": [{"device": "keyboard", "input": "ralt+l"}]}})
    assert sb.get_action_binding("v_test") == ["ralt", "l"]


def test_get_action_binding_no_keyboard_binding(monkeypatch):
    monkeypatch.setattr(sb, "load_bindings", lambda: {})
    monkeypatch.setattr(sb, "load_all_actions", lambda: {"v_test": {"bindings": [{"device": "joystick", "input": "js1_button1"}]}})
    assert sb.get_action_binding("v_test") is None


def test_check_keyword_binding_unbound(monkeypatch):
    monkeypatch.setattr(sb, "load_keywords", lambda: {"train": "v_unbound"})
    monkeypatch.setattr(sb, "get_action_binding", lambda act: None)
    has_key, kw, val = sb.check_keyword_binding("train")
    assert has_key is False
    assert kw == "train"
    assert val == "v_unbound"


def test_check_keyword_binding_bound(monkeypatch):
    monkeypatch.setattr(sb, "load_keywords", lambda: {"train": "v_bound"})
    monkeypatch.setattr(sb, "get_action_binding", lambda act: ["n"])
    has_key, kw, val = sb.check_keyword_binding("train")
    assert has_key is True
    assert kw == "train"
    assert val == "v_bound"


def test_check_keyword_binding_unknown(monkeypatch):
    monkeypatch.setattr(sb, "load_keywords", lambda: {"train": "v_bound"})
    has_key, kw, val = sb.check_keyword_binding("introuvable")
    assert has_key is False
    assert kw is None
    assert val is None


def test_resolve_does_not_cross_match_generic_words(monkeypatch):
    """Vérifie que des mots génériques ('mode', 'allume') ne provoquent pas de fausses correspondances."""
    monkeypatch.setattr(sb, "load_keywords", lambda: {
        "mode vtol": "v_vtol_toggle",
        "allume les phares": "v_lights"
    })
    # 'mode quantique' ne doit pas matcher 'mode vtol'
    assert sb.resolve_keyword("mode quantique") is None
    # 'allume les boucliers' ne doit pas matcher 'allume les phares'
    assert sb.resolve_keyword("allume les boucliers") is None

