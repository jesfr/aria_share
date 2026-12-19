"""
Session AH — "2 voix qui s'activent" (rapporte par l'utilisateur, des fois).

Bug distinct de la generation abandonnee qui ressurgit (deja corrige) : ici
les DEUX lectures sont legitimes (une alerte HUD en cours + une nouvelle
reponse principale qui demarre), juste jamais coordonnees -- rien
n'empechait speak_from_queue() de demarrer pendant qu'une alerte HUD parlait
encore, produisant un chevauchement audio reel. Fix : speak_from_queue()
barge-in (stop_speaking()) sur toute lecture en cours avant de commencer,
symetrique au barge-in "critical" deja existant cote tts_queue.
"""
import asyncio

import numpy as np
import pytest

import core.voice as voice


@pytest.fixture
def voice_isolated(monkeypatch):
    monkeypatch.setattr(voice, "_speaking_count", 0)
    monkeypatch.setattr(voice, "is_speaking", False)
    monkeypatch.setattr(voice, "_muted", False)
    voice._speaking_stop.clear()
    yield voice


def _fingerprint(text: str) -> np.ndarray:
    return np.array([ord(c) for c in text[:8]], dtype=np.float32)


def _install_fakes(monkeypatch, play_log, gen_delay=0.05):
    async def fake_kokoro_generate(text):
        await asyncio.sleep(gen_delay)
        return _fingerprint(text)

    async def fake_play_pcm(audio, epoch0=None, **kwargs):
        if epoch0 is not None and voice._stop_epoch != epoch0:
            return
        play_log.append(("kokoro", audio))

    async def fake_speak_edge(text, epoch0=None):
        if epoch0 is not None and voice._stop_epoch != epoch0:
            return
        play_log.append(("edge", text))

    monkeypatch.setattr(voice, "_kokoro_generate", fake_kokoro_generate)
    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm)
    monkeypatch.setattr(voice, "_speak_edge", fake_speak_edge)
    monkeypatch.setattr(voice, "_resolve_engine", lambda: "kokoro")


def test_new_response_barges_in_on_playing_hud_alert(voice_isolated, monkeypatch):
    """Une alerte HUD en cours ne doit jamais se superposer a une nouvelle
    reponse qui demarre -- une seule des deux doit effectivement jouer."""
    play_log = []
    _install_fakes(monkeypatch, play_log, gen_delay=0.3)

    async def scenario():
        hud_task = asyncio.create_task(voice.speak("Alerte bouclier critique.", source="hud-warning"))
        await asyncio.sleep(0.05)   # generation HUD en cours -> is_speaking=True
        assert voice.is_speaking is True

        q = asyncio.Queue()
        await q.put("Nouvelle reponse.")
        await q.put(None)
        await voice.speak_from_queue(q)
        await hud_task

    asyncio.run(scenario())
    kokoro_plays = [a for engine, a in play_log if engine == "kokoro"]
    assert len(kokoro_plays) == 1, f"une seule lecture doit passer, {len(kokoro_plays)} ont joue"
    assert np.array_equal(kokoro_plays[0], _fingerprint("Nouvelle reponse.")), \
        "la reponse deliberee du joueur doit gagner sur l'alerte HUD"


def test_speak_from_queue_calls_stop_speaking_when_busy(voice_isolated, monkeypatch):
    calls = []
    monkeypatch.setattr(voice, "stop_speaking", lambda: calls.append("stop"))
    monkeypatch.setattr(voice, "is_speaking", True)
    _install_fakes(monkeypatch, [], gen_delay=0.01)

    async def scenario():
        q = asyncio.Queue()
        await q.put(None)
        await voice.speak_from_queue(q)

    asyncio.run(scenario())
    assert calls == ["stop"]


def test_speak_from_queue_no_barge_in_when_idle(voice_isolated, monkeypatch):
    calls = []
    monkeypatch.setattr(voice, "stop_speaking", lambda: calls.append("stop"))
    _install_fakes(monkeypatch, [], gen_delay=0.01)

    async def scenario():
        q = asyncio.Queue()
        await q.put(None)
        await voice.speak_from_queue(q)

    asyncio.run(scenario())
    assert calls == []


def test_speak_logs_source_and_engine(voice_isolated, monkeypatch, caplog):
    _install_fakes(monkeypatch, [], gen_delay=0.01)
    import logging
    with caplog.at_level(logging.INFO, logger="voice"):
        asyncio.run(voice.speak("Test phrase.", source="hud-critical"))
    messages = [r.getMessage() for r in caplog.records]
    assert any("hud-critical" in m and "Test phrase." in m for m in messages)
    assert any("TTS debut" in m for m in messages)
    assert any("TTS fin" in m for m in messages)


def test_speak_logs_abandoned_marker(voice_isolated, monkeypatch, caplog):
    play_log = []
    _install_fakes(monkeypatch, play_log, gen_delay=0.3)
    import logging

    async def scenario():
        t = asyncio.create_task(voice.speak("Abandonnee.", source="hud-warning"))
        await asyncio.sleep(0.05)
        voice.stop_speaking()
        await t

    with caplog.at_level(logging.INFO, logger="voice"):
        asyncio.run(scenario())
    messages = [r.getMessage() for r in caplog.records]
    assert any("ABANDONNE" in m for m in messages)
