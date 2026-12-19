"""
Bouton mute (overlay) : coupe tout le vocal ARIA. speak() est le point de
passage unique (réponse principale via speak_from_queue, alertes HUD via
tts_queue._run()) -- une seule coupe dans speak() suffit pour les deux.
"""
import asyncio

import pytest

import core.voice as voice


@pytest.fixture
def voice_isolated(monkeypatch):
    monkeypatch.setattr(voice, "_muted", False)
    monkeypatch.setattr(voice, "_speaking_count", 0)
    monkeypatch.setattr(voice, "is_speaking", False)
    voice._speaking_stop.clear()
    yield voice


def test_unmuted_by_default(voice_isolated):
    assert voice_isolated.is_muted() is False


def test_set_muted_true(voice_isolated):
    voice_isolated.set_muted(True)
    assert voice_isolated.is_muted() is True


def test_toggle_mute_flips_and_returns_new_state(voice_isolated):
    assert voice_isolated.toggle_mute() is True
    assert voice_isolated.is_muted() is True
    assert voice_isolated.toggle_mute() is False
    assert voice_isolated.is_muted() is False


def test_set_muted_true_stops_current_speech(voice_isolated, monkeypatch):
    calls = []
    monkeypatch.setattr(voice_isolated, "stop_speaking", lambda: calls.append("stop"))
    voice_isolated.set_muted(True)
    assert calls == ["stop"]


def test_set_muted_false_does_not_call_stop(voice_isolated, monkeypatch):
    calls = []
    monkeypatch.setattr(voice_isolated, "stop_speaking", lambda: calls.append("stop"))
    voice_isolated.set_muted(False)
    assert calls == []


def test_speak_is_noop_while_muted(voice_isolated, monkeypatch):
    gen_calls = []

    async def fake_kokoro_generate(text):
        gen_calls.append(text)
        return None

    monkeypatch.setattr(voice_isolated, "_kokoro_generate", fake_kokoro_generate)
    monkeypatch.setattr(voice_isolated, "_resolve_engine", lambda: (_ for _ in ()).throw(
        AssertionError("speak() ne doit meme pas resoudre le moteur si mute")))
    voice_isolated.set_muted(True)

    asyncio.run(voice_isolated.speak("phrase test"))
    assert gen_calls == []


def test_speak_works_normally_when_unmuted(voice_isolated, monkeypatch):
    play_log = []

    async def fake_kokoro_generate(text):
        return "audio"

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        play_log.append(audio)

    monkeypatch.setattr(voice_isolated, "_kokoro_generate", fake_kokoro_generate)
    monkeypatch.setattr(voice_isolated, "_play_pcm", fake_play_pcm)
    monkeypatch.setattr(voice_isolated, "_resolve_engine", lambda: "kokoro")

    asyncio.run(voice_isolated.speak("phrase test"))
    assert play_log == ["audio"]
