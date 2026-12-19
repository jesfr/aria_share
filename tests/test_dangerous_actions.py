"""
Garde des actions dangereuses (ejection, autodestruction) -- durcie suite a
une revue externe (session AM) :

1. _CONFIRM_WORDS ne contient plus "oui"/"yes"/"ok"/"go" -- mots trop
   courants pour confirmer une action grave sur une fenetre de 15s via une
   transcription vocale faillible. Le prompt affiche demande explicitement
   "confirme".
2. _is_dangerous_keyword() verifie aussi l'action REELLEMENT resolue par
   sc_keywords.json, pas seulement la phrase brute de l'utilisateur -- un
   mot-cle perso ("sortie d'urgence") peut mener a une action dangereuse
   ("v_eject") sans qu'aucun mot dangereux n'apparaisse dans ce que
   l'utilisateur a dit, contournant l'ancienne garde.
"""
import pytest

import core.ai as ai
import core.sc_bindings as sb


def test_confirm_words_excludes_common_conversational_words():
    """oui/yes/ok/go retires -- trop risques d'apparaitre par accident
    dans les 15s suivant une action dangereuse en attente."""
    assert "oui" not in ai._CONFIRM_WORDS
    assert "yes" not in ai._CONFIRM_WORDS
    assert "ok" not in ai._CONFIRM_WORDS
    assert "go" not in ai._CONFIRM_WORDS


def test_confirm_words_still_contains_deliberate_confirmations():
    assert "confirme" in ai._CONFIRM_WORDS
    assert "affirmatif" in ai._CONFIRM_WORDS


def test_is_confirmation_no_longer_triggered_by_ok():
    assert ai._is_confirmation("ok") is False
    assert ai._is_confirmation("go") is False


def test_is_confirmation_still_works_with_confirme():
    assert ai._is_confirmation("confirme") is True
    assert ai._is_confirmation("oui confirme") is True


def test_is_dangerous_catches_literal_keyword():
    """Comportement inchange : un mot dangereux dans la phrase brute est
    toujours detecte (independamment de toute resolution)."""
    assert ai._is_dangerous_keyword("éjection") is True
    assert ai._is_dangerous_keyword("autodestruction") is True
    assert ai._is_dangerous_keyword("vision nocturne") is False


def test_is_dangerous_catches_resolved_action_not_in_raw_phrase(monkeypatch):
    """Cas reel signale par la revue externe : un mot-cle perso sans mot
    dangereux resout vers une action SC dangereuse -- doit etre bloque."""
    monkeypatch.setattr(sb, "load_keywords", lambda: {"sortie d'urgence": "v_eject"})
    assert "eject" not in "sortie d'urgence"  # la phrase brute ne le contient pas
    assert ai._is_dangerous_keyword("sortie d'urgence") is True


def test_is_dangerous_false_when_resolved_action_is_safe(monkeypatch):
    monkeypatch.setattr(sb, "load_keywords", lambda: {"vision nocturne": "v_light_amplification_toggle"})
    assert ai._is_dangerous_keyword("vision nocturne") is False


def test_is_dangerous_dict_command_relies_on_raw_phrase(monkeypatch):
    """Commande directe (hold_key) : pas de nom d'action semantique a
    inspecter, seule la phrase brute reste le signal disponible."""
    monkeypatch.setattr(sb, "load_keywords",
                         lambda: {"autodestruction": {"type": "hold_key", "key": "backspace", "duration": 2.0}})
    assert ai._is_dangerous_keyword("autodestruction") is True   # la phrase elle-meme matche


def test_is_dangerous_no_match_does_not_crash(monkeypatch):
    monkeypatch.setattr(sb, "load_keywords", lambda: {})
    assert ai._is_dangerous_keyword("café tranquille") is False
