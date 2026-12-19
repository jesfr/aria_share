"""
Disjoncteur edge-tts (2026-10-11). Depuis le 2026-10-10, le service Edge TTS
de Microsoft repond 403 a toutes les requetes depuis l'Europe (edge-tts
7.2.8 = derniere version publiee, meme erreur sur des installations
independantes, rany2/edge-tts#490). Avant ce correctif, le mode "auto" (edge
des que Star Citizen tourne) laissait ARIA totalement muette : l'erreur
remontait de speak() et plus rien n'etait lu -- constate sur data/aria.log
(chaque phrase : "TTS stream erreur: 403 ... TTS fin 0.2s", aucun son).
"""
import asyncio

import numpy as np
import pytest

import core.voice as voice


@pytest.fixture
def voice_edge(monkeypatch):
    monkeypatch.setattr(voice, "_speaking_count", 0)
    monkeypatch.setattr(voice, "is_speaking", False)
    voice._speaking_stop.clear()
    monkeypatch.setattr(voice, "_muted", False)
    monkeypatch.setattr(voice, "_TTS_ENGINE", "auto")
    monkeypatch.setattr(voice, "_is_game_running", lambda: True)
    monkeypatch.setattr(voice, "_edge_down_until", 0.0)
    monkeypatch.setattr(voice, "_load_cached_audio", lambda text: None)
    yield voice


def _wire_local_voice(monkeypatch):
    kokoro_calls, played = [], []

    async def fake_kokoro_generate(text):
        kokoro_calls.append(text)
        return np.array([1.0], dtype=np.float32)

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        played.append(audio)

    monkeypatch.setattr(voice, "_kokoro_generate", fake_kokoro_generate)
    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm)
    return kokoro_calls, played


def test_edge_failure_falls_back_to_local_voice_instead_of_silence(voice_edge, monkeypatch):
    """Le coeur du bug : edge leve (403) -> la phrase doit quand meme etre lue
    par Kokoro, pas perdue."""
    kokoro_calls, played = _wire_local_voice(monkeypatch)

    async def failing_edge(text, epoch0=None):
        raise RuntimeError("403, message='Invalid response status'")

    monkeypatch.setattr(voice, "_speak_edge", failing_edge)

    asyncio.run(voice.speak("Bouclier arriere endommage !"))

    assert kokoro_calls == ["Bouclier arriere endommage !"]
    assert len(played) == 1, "la phrase doit etre jouee avec la voix locale"
    assert voice._last_tts_used == "kokoro"


def test_circuit_breaker_stops_retrying_edge_on_next_phrases(voice_edge, monkeypatch):
    """Apres un echec, les phrases suivantes vont directement sur Kokoro (pas
    de nouvelle requete vers un service en panne a chaque phrase)."""
    kokoro_calls, _ = _wire_local_voice(monkeypatch)
    edge_calls = []

    async def failing_edge(text, epoch0=None):
        edge_calls.append(text)
        raise RuntimeError("403")

    monkeypatch.setattr(voice, "_speak_edge", failing_edge)

    asyncio.run(voice.speak("Premiere."))
    asyncio.run(voice.speak("Deuxieme."))
    asyncio.run(voice.speak("Troisieme."))

    assert edge_calls == ["Premiere."], "edge ne doit etre tente qu'une fois tant que le disjoncteur est ouvert"
    assert kokoro_calls == ["Premiere.", "Deuxieme.", "Troisieme."]
    assert voice._resolve_engine() == "kokoro"


def test_edge_is_retried_after_the_breaker_delay(voice_edge, monkeypatch):
    """Un service qui revient doit etre retrouve tout seul, sans relancer ARIA."""
    _wire_local_voice(monkeypatch)
    edge_ok = []

    async def failing_edge(text, epoch0=None):
        raise RuntimeError("403")

    monkeypatch.setattr(voice, "_speak_edge", failing_edge)
    asyncio.run(voice.speak("Panne."))
    assert voice._resolve_engine() == "kokoro"

    # Delai ecoule : le disjoncteur se referme, edge est de nouveau tente
    monkeypatch.setattr(voice, "_edge_down_until", 0.0)
    assert voice._resolve_engine() == "edge"

    async def working_edge(text, epoch0=None):
        edge_ok.append(text)

    monkeypatch.setattr(voice, "_speak_edge", working_edge)
    asyncio.run(voice.speak("Retour du service."))
    assert edge_ok == ["Retour du service."]


def test_changing_engine_in_settings_resets_the_breaker(voice_edge, monkeypatch):
    monkeypatch.setattr(voice, "_edge_down_until", 10 ** 12)
    assert voice._resolve_engine() == "kokoro"
    voice.set_tts_engine("auto")
    assert voice._edge_down_until == 0.0
    assert voice._resolve_engine() == "edge"


def test_abandoned_speech_is_not_replayed_by_the_fallback(voice_edge, monkeypatch):
    """Barge-in pendant la tentative edge : la phrase abandonnee ne doit PAS
    ressurgir via le repli local (meme garde-fou epoch que le reste de speak())."""
    kokoro_calls, _ = _wire_local_voice(monkeypatch)

    async def edge_fails_after_barge_in(text, epoch0=None):
        voice._stop_epoch += 1   # stop_speaking() survient pendant la requete
        raise RuntimeError("403")

    monkeypatch.setattr(voice, "_speak_edge", edge_fails_after_barge_in)

    asyncio.run(voice.speak("Phrase coupee."))

    assert kokoro_calls == []


def test_speak_edge_removes_temp_file_when_synthesis_fails(monkeypatch, tmp_path):
    """Une synthese edge ratee ne doit pas laisser un .mp3 vide par phrase."""
    created = []

    class FakeCommunicate:
        def __init__(self, text, voice_name):
            pass

        async def save(self, path):
            created.append(path)
            raise RuntimeError("403")

    monkeypatch.setattr(voice.edge_tts, "Communicate", FakeCommunicate)
    monkeypatch.setattr(voice, "_init_pygame", lambda: None)

    with pytest.raises(RuntimeError):
        asyncio.run(voice._speak_edge("Test."))

    import os
    assert len(created) == 1
    assert not os.path.exists(created[0]), "le fichier temporaire doit etre supprime en cas d'echec"
