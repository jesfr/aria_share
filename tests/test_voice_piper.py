"""
Piper (ONNX) evalue comme alternative optionnelle a Kokoro (session AM,
revue externe) : plus leger (ONNX Runtime vs PyTorch complet), cense mieux
resister a la contention CPU en jeu. Integre comme moteur SELECTIONNABLE
(tts_engine: "piper") sans changer le defaut/comportement "auto" existant
-- ces tests verifient le branchement (dispatch, taux d'echantillonnage,
non-utilisation du cache Kokoro), pas la qualite audio (non verifiable
sans ecoute reelle).
"""
import asyncio

import numpy as np
import pytest

import core.voice as voice


@pytest.fixture
def voice_isolated(monkeypatch):
    monkeypatch.setattr(voice, "_speaking_count", 0)
    monkeypatch.setattr(voice, "is_speaking", False)
    voice._speaking_stop.clear()
    monkeypatch.setattr(voice, "_TTS_ENGINE", "piper")
    yield voice
    monkeypatch.setattr(voice, "_TTS_ENGINE", "kokoro")


def test_speak_with_piper_engine_calls_piper_generate(voice_isolated, monkeypatch):
    calls = []
    played = []

    async def fake_piper_generate(text):
        calls.append(text)
        return np.array([1.0, 2.0], dtype=np.float32)

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        played.append((audio, kwargs.get("samplerate")))

    monkeypatch.setattr(voice, "_piper_generate", fake_piper_generate)
    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm)

    asyncio.run(voice.speak("Bouclier critique."))

    assert calls == ["Bouclier critique."]
    assert len(played) == 1
    assert played[0][1] == voice._PIPER_SAMPLE_RATE


def test_speak_with_piper_engine_ignores_kokoro_cache(voice_isolated, monkeypatch):
    """Le cache pre-genere est specifique a Kokoro (24kHz) -- le rejouer sous
    Piper (22050Hz) donnerait un audio deforme. Doit toujours generer via
    Piper, jamais consulter _load_cached_audio."""
    cache_calls = []
    piper_calls = []

    monkeypatch.setattr(voice, "_load_cached_audio",
                         lambda text: cache_calls.append(text) or np.array([9.0]))

    async def fake_piper_generate(text):
        piper_calls.append(text)
        return np.array([1.0], dtype=np.float32)

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        pass

    monkeypatch.setattr(voice, "_piper_generate", fake_piper_generate)
    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm)

    asyncio.run(voice.speak("Bouclier avant critique !"))

    assert cache_calls == [], "le cache Kokoro ne doit jamais etre consulte sous Piper"
    assert piper_calls == ["Bouclier avant critique !"]


def test_piper_error_falls_back_to_edge(voice_isolated, monkeypatch):
    """Meme filet de securite que Kokoro : si Piper echoue (ex: modele
    introuvable), bascule sur edge-tts plutot que de rester muet."""
    edge_calls = []

    async def failing_piper_generate(text):
        raise RuntimeError("modele Piper introuvable")

    async def fake_speak_edge(text, epoch0=None):
        edge_calls.append(text)

    monkeypatch.setattr(voice, "_piper_generate", failing_piper_generate)
    monkeypatch.setattr(voice, "_speak_edge", fake_speak_edge)

    asyncio.run(voice.speak("Test."))

    assert edge_calls == ["Test."]
    assert voice._last_tts_used == "edge(err)"


def test_last_tts_used_labeled_piper_on_success(voice_isolated, monkeypatch):
    async def fake_piper_generate(text):
        return np.array([1.0], dtype=np.float32)

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        pass

    monkeypatch.setattr(voice, "_piper_generate", fake_piper_generate)
    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm)

    asyncio.run(voice.speak("Ok."))
    assert voice._last_tts_used == "piper"


def test_resolve_engine_passes_through_piper_unchanged(monkeypatch):
    monkeypatch.setattr(voice, "_TTS_ENGINE", "piper")
    assert voice._resolve_engine() == "piper"
    monkeypatch.setattr(voice, "_TTS_ENGINE", "kokoro")


def test_auto_mode_behavior_unchanged_by_piper_addition(monkeypatch):
    """L'ajout de Piper ne doit PAS changer le comportement existant du mode
    'auto' (edge si jeu lance, kokoro sinon) -- Piper reste strictement
    opt-in via tts_engine: 'piper' explicite."""
    monkeypatch.setattr(voice, "_TTS_ENGINE", "auto")
    monkeypatch.setattr(voice, "_is_game_running", lambda: True)
    assert voice._resolve_engine() == "edge"
    monkeypatch.setattr(voice, "_is_game_running", lambda: False)
    assert voice._resolve_engine() == "kokoro"
