"""Licence SDK section 5 : les données de télémétrie restent sur le PC."""
import asyncio
import logging
import time

import pytest

from core import telemetry, tts_queue, voice

SECRET = "Bouclier arrière critique sentinelle 4271"


@pytest.fixture
def speech(monkeypatch):
    """Enregistre ce qui part vers la voix locale et vers le service en ligne."""
    seen = {"local": [], "online": []}

    async def kokoro(text):
        seen["local"].append(text)
        return voice.np.zeros(10, dtype="float32")

    async def edge(text, epoch):
        seen["online"].append(text)

    async def play(*args, **kwargs):
        return None

    monkeypatch.setattr(voice, "_kokoro_generate", kokoro)
    monkeypatch.setattr(voice, "_speak_edge", edge)
    monkeypatch.setattr(voice, "_play_pcm", play)
    monkeypatch.setattr(voice, "_load_cached_audio", lambda text: None)
    monkeypatch.setattr(voice, "_muted", False)
    monkeypatch.setattr(voice, "_TTS_ENGINE", "edge")  # même si le joueur préfère edge
    return seen


def test_local_only_never_uses_the_online_voice_nor_the_log(speech, caplog):
    caplog.set_level(logging.DEBUG)
    asyncio.run(voice.speak(SECRET, local_only=True))
    assert speech["local"] == [SECRET] and speech["online"] == []
    assert "sentinelle" not in caplog.text


def test_local_only_stays_silent_when_the_local_voice_fails(speech, monkeypatch, caplog):
    async def broken(text):
        raise RuntimeError("kokoro absent")

    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(voice, "_kokoro_generate", broken)
    asyncio.run(voice.speak(SECRET, local_only=True))
    assert speech["online"] == []
    assert "sentinelle" not in caplog.text


def test_queued_alert_keeps_the_local_flag(speech, caplog):
    caplog.set_level(logging.DEBUG)
    tts_queue.speak_hud(SECRET, "warning", local_only=True)
    end = time.time() + 5
    while not speech["local"] and time.time() < end:
        time.sleep(0.02)
    assert speech["local"] == [SECRET] and speech["online"] == []
    assert "sentinelle" not in caplog.text


def test_prompt_and_tools_carry_no_ship_value(monkeypatch):
    from core import ai

    monkeypatch.setattr(telemetry, "get_snapshot", lambda: pytest.fail("lu par l'IA"))
    monkeypatch.setattr(telemetry, "hud_zones", lambda: pytest.fail("lu par l'IA"))
    assert ai.build_system_blocks()
    assert not any(t["name"] == "get_hud_state" for t in ai._tools_with_cache())


@pytest.mark.parametrize("worker_kind", ["voice", "chat"])
def test_ship_question_never_reaches_the_ai(worker_kind, speech, monkeypatch):
    from PyQt6.QtCore import QCoreApplication

    import ui.chat_panel as chat
    import ui.overlay as overlay

    app = QCoreApplication.instance() or QCoreApplication([])
    answer = "Boucliers à 40 pour cent."
    monkeypatch.setattr(telemetry, "try_answer", lambda text: answer)

    async def forbidden(*args, **kwargs):
        raise AssertionError("IA en ligne appelée")

    history, got = [], []
    if worker_kind == "voice":
        monkeypatch.setattr(overlay, "ask", forbidden)
        worker = overlay.WorkerThread(history, None, preset_text="état des boucliers")
        worker.result_ready.connect(lambda question, reply: got.append(reply))
    else:
        monkeypatch.setattr(chat, "ask", forbidden)
        worker = chat.ChatWorker("état des boucliers", history)
        worker.local_reply.connect(got.append)
    worker.run()

    assert got == [answer] and history == []
    assert speech["local"] == [answer] and speech["online"] == []
    assert app


def test_simultaneous_warnings_are_all_spoken_in_order(speech):
    phrases = ["Coque endommagée.", "Leurres bientôt épuisés.", "Carburant quantique faible."]
    for phrase in phrases:
        tts_queue.speak_hud(phrase, "warning", local_only=True)
    end = time.time() + 5
    while len(speech["local"]) < 3 and time.time() < end:
        time.sleep(0.02)
    assert speech["local"] == phrases
