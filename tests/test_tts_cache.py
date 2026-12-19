"""
Cache TTS pre-genere (session AM, revue externe) : les phrases d'alerte HUD
sont un ensemble fini connu a l'avance -- tools/pregenerate_tts.py les
genere hors jeu en Kokoro, core/voice.py::speak() les rejoue depuis le
cache au lieu de regenerer a chaque declenchement (latence/CPU nuls
pendant le combat, quand Kokoro sature).
"""
import asyncio
import importlib.util
from pathlib import Path

import numpy as np
import pytest

import core.voice as voice

_TOOLS_DIR = Path(__file__).parent.parent / "tools"


def _load_pregenerate_module():
    spec = importlib.util.spec_from_file_location(
        "pregenerate_tts", _TOOLS_DIR / "pregenerate_tts.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "_tts_cache_dir", lambda: tmp_path)
    return tmp_path


def test_cache_key_is_deterministic():
    assert voice._tts_cache_key("Bouclier avant critique !") == \
           voice._tts_cache_key("Bouclier avant critique !")


def test_cache_key_differs_per_text():
    assert voice._tts_cache_key("A") != voice._tts_cache_key("B")


def test_load_cached_audio_returns_none_when_missing(cache_dir):
    assert voice._load_cached_audio("jamais genere") is None


def test_load_cached_audio_returns_saved_array(cache_dir):
    text = "Coque avant critique !"
    audio = np.array([1.0, 2.0, 3.0], dtype=np.float32)
    path = cache_dir / f"{voice._tts_cache_key(text)}.npy"
    np.save(path, audio)
    loaded = voice._load_cached_audio(text)
    assert loaded is not None
    assert np.array_equal(loaded, audio)


def test_load_cached_audio_handles_corrupt_file_gracefully(cache_dir):
    text = "corrompu"
    path = cache_dir / f"{voice._tts_cache_key(text)}.npy"
    path.write_bytes(b"pas un vrai .npy")
    assert voice._load_cached_audio(text) is None


@pytest.fixture
def voice_isolated(monkeypatch):
    monkeypatch.setattr(voice, "_speaking_count", 0)
    monkeypatch.setattr(voice, "is_speaking", False)
    voice._speaking_stop.clear()
    yield voice


def test_speak_uses_cache_and_skips_kokoro_generate(cache_dir, voice_isolated, monkeypatch):
    """L'apport reel : quand une phrase est en cache, _kokoro_generate() ne
    doit JAMAIS etre appelee -- c'est ce qui elimine la charge CPU/latence."""
    text = "Bouclier avant critique !"
    cached_audio = np.array([9.0, 9.0], dtype=np.float32)
    np.save(cache_dir / f"{voice._tts_cache_key(text)}.npy", cached_audio)

    generate_calls = []
    play_log = []

    async def fake_kokoro_generate(t):
        generate_calls.append(t)
        return np.array([0.0], dtype=np.float32)

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        play_log.append(audio)

    monkeypatch.setattr(voice, "_kokoro_generate", fake_kokoro_generate)
    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm)

    asyncio.run(voice.speak(text))

    assert generate_calls == [], "_kokoro_generate ne doit pas etre appelee sur un cache hit"
    assert len(play_log) == 1
    assert np.array_equal(play_log[0], cached_audio)


def test_speak_falls_back_to_live_generation_when_not_cached(cache_dir, voice_isolated, monkeypatch):
    generate_calls = []
    play_log = []

    async def fake_kokoro_generate(t):
        generate_calls.append(t)
        return np.array([1.0], dtype=np.float32)

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        play_log.append(audio)

    monkeypatch.setattr(voice, "_kokoro_generate", fake_kokoro_generate)
    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm)

    asyncio.run(voice.speak("Jamais pregeneree, texte dynamique de reponse IA."))

    assert generate_calls == ["Jamais pregeneree, texte dynamique de reponse IA."]
    assert len(play_log) == 1


def test_collect_fixed_phrases_covers_the_telemetry_alerts():
    import tools.pregenerate_tts as pregen

    phrases = pregen.collect_fixed_phrases()
    assert {"Alerte missile !", "Bouclier avant critique !", "Coque critique !",
            "Leurres épuisés !", "Oxygène faible !"} <= phrases
