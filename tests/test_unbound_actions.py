"""
Tests de vérification que les actions sans touche configurée ne sont JAMAIS proclamées
comme ayant été exécutées, et informent clairement le pilote qu'un raccourci doit être défini.
"""
import asyncio
import pytest
import core.ai as ai
import core.sc_bindings as sb


@pytest.fixture
def mock_sc_env(monkeypatch):
    """Environnement contrôlé avec une action liée et une action non liée."""
    keywords = {
        "train": "v_deploy_landing_system",
        "mode quantique": "v_toggle_quantum_mode",
        "coupe tout": "v_flightready",
    }
    # v_deploy_landing_system a une touche ('n')
    # v_toggle_quantum_mode n'a AUCUNE touche clavier
    # v_flightready a une touche ('altleft+r')
    monkeypatch.setattr(sb, "load_keywords", lambda: keywords)
    monkeypatch.setattr(ai, "load_keywords", lambda: keywords)  # importée par nom dans core.ai
    # Aucune dépendance aux fichiers de l'utilisateur ni à la base du jeu
    bound = {"v_deploy_landing_system": {"keys": ["n"]}, "v_flightready": {"keys": ["altleft", "r"]}}
    monkeypatch.setattr(sb, "load_bindings", lambda: bound)
    monkeypatch.setattr(sb, "load_all_actions", lambda: {})
    
    def fake_get_action_binding(act_name):
        if act_name == "v_deploy_landing_system":
            return ["n"]
        if act_name == "v_flightready":
            return ["altleft", "r"]
        return None

    monkeypatch.setattr(sb, "get_action_binding", fake_get_action_binding)
    return keywords


def test_fast_path_vocal_unbound_action(mock_sc_env):
    """Si l'action vocale n'a pas de touche, ARIA prévient le pilote au lieu de dire 'Action déclenchée'."""
    reply = asyncio.run(ai.ask("active mode quantique", []))
    assert "Aucune touche configurée pour 'mode quantique'" in reply
    assert "Action 'mode quantique' déclenchée" not in reply


def test_fast_path_vocal_bound_action(mock_sc_env, monkeypatch):
    """Si l'action vocale a une touche configurée, ARIA l'exécute."""
    pressed = []
    monkeypatch.setattr(sb, "_press_keys", lambda keys, **kw: pressed.append(keys) or True)
    reply = asyncio.run(ai.ask("active train", []))
    assert reply == "Action 'train' déclenchée."
    assert pressed == [["n"]]


def test_fast_path_direct_short_unbound_action(mock_sc_env):
    """Si un message court correspond à une action non liée, ARIA prévient le pilote."""
    reply = asyncio.run(ai.ask("mode quantique", []))
    assert "Aucune touche configurée pour 'mode quantique'" in reply
    assert "Action 'mode quantique' déclenchée" not in reply


def test_fast_path_direct_short_bound_action(mock_sc_env, monkeypatch):
    """Si un message court correspond à une action liée, ARIA l'exécute."""
    pressed = []
    monkeypatch.setattr(sb, "_press_keys", lambda keys, **kw: pressed.append(keys) or True)
    reply = asyncio.run(ai.ask("train", []))
    assert reply == "Action 'train' déclenchée."
    assert pressed == [["n"]]


def test_tool_trigger_sc_action_unbound(mock_sc_env):
    """L'outil trigger_sc_action prévient explicitement de l'absence de touche configurée."""
    result = asyncio.run(ai._execute_tool("trigger_sc_action", {"keyword": "mode quantique"}))
    assert "Aucune touche configurée pour 'mode quantique'" in result
    assert "v_toggle_quantum_mode" in result
    assert "déclenchée" not in result


def test_tool_trigger_sc_action_bound(mock_sc_env, monkeypatch):
    """L'outil trigger_sc_action fonctionne normalement quand une touche existe."""
    pressed = []
    monkeypatch.setattr(sb, "_press_keys", lambda keys, **kw: pressed.append(keys) or True)
    result = asyncio.run(ai._execute_tool("trigger_sc_action", {"keyword": "train"}))
    assert "Action 'train' déclenchée" in result
    assert pressed == [["n"]]


def test_tool_trigger_sc_action_unknown(mock_sc_env):
    """Mot-clé totalement inconnu."""
    result = asyncio.run(ai._execute_tool("trigger_sc_action", {"keyword": "bouclier temporel"}))
    assert "Aucune action configurée pour 'bouclier temporel'" in result
