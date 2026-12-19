"""
Pre-filtre STT local (faster-whisper) evalue comme alternative/complement
a Groq (session AM, revue externe) : demarre les deux transcriptions en
parallele, agit immediatement si le LOCAL termine en premier ET matche un
fast-path deja connu -- sinon attend/utilise Groq comme avant (comportement
historique inchange dans tous les cas ou le pre-filtre n'aide pas).

Precision mesuree reellement (round-trip Piper -> faster-whisper "base",
CPU) : fiable sur des phrases completes courtes, PAS fiable sur des mots
isoles/acronymes -- d'ou la regle stricte : le texte local n'est jamais la
reponse finale, seulement un candidat qui doit matcher EXACTEMENT un motif
fast-path deja reconnu par core.ai (memes fonctions que le chemin normal).
"""
import asyncio

import numpy as np
import pytest

import core.voice as voice


@pytest.fixture
def voice_isolated(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fausse_cle_000")   # la course n'existe qu'avec Groq
    monkeypatch.setattr(voice, "_speaking_count", 0)
    monkeypatch.setattr(voice, "is_speaking", False)
    voice._speaking_stop.clear()
    yield voice


# -- try_local_fastpath : ne retourne QUE sur un match fast-path connu ------

def test_try_local_fastpath_returns_text_on_known_command(monkeypatch):
    monkeypatch.setattr(voice, "transcribe_local", lambda audio, sr=16000: "ouvre la map")
    result = voice.try_local_fastpath(np.zeros(100, dtype=np.float32))
    assert result == "ouvre la map"


def test_try_local_fastpath_returns_text_on_direct_key(monkeypatch):
    monkeypatch.setattr(voice, "transcribe_local", lambda audio, sr=16000: "appuie sur F1")
    result = voice.try_local_fastpath(np.zeros(100, dtype=np.float32))
    assert result == "appuie sur F1"


def test_try_local_fastpath_returns_none_on_unrecognized_text(monkeypatch):
    """Cas reel mesure : transcription locale degradee sur un mot isole
    ('inventaire' -> 'Aventaire') -- ne doit jamais etre utilisee telle
    quelle, juste echouer a matcher et retomber sur Groq."""
    monkeypatch.setattr(voice, "transcribe_local", lambda audio, sr=16000: "Aventaire")
    result = voice.try_local_fastpath(np.zeros(100, dtype=np.float32))
    assert result is None


def test_try_local_fastpath_returns_none_on_long_question(monkeypatch):
    """Une vraie question (pas un fast-path) ne doit jamais etre "executee"
    localement -- seule Groq doit la traiter."""
    monkeypatch.setattr(voice, "transcribe_local",
                         lambda audio, sr=16000: "quelle est la meilleure route commerciale pour Hurston")
    result = voice.try_local_fastpath(np.zeros(100, dtype=np.float32))
    assert result is None


def test_try_local_fastpath_returns_none_on_empty_transcription(monkeypatch):
    monkeypatch.setattr(voice, "transcribe_local", lambda audio, sr=16000: "")
    assert voice.try_local_fastpath(np.zeros(100, dtype=np.float32)) is None


def test_try_local_fastpath_degrades_gracefully_when_model_unavailable(monkeypatch):
    """faster-whisper non installe / modele indisponible -> None, jamais
    d'exception qui remonterait et casserait le pipeline vocal."""
    def _boom(audio, sr=16000):
        raise RuntimeError("faster-whisper non installe")
    monkeypatch.setattr(voice, "transcribe_local", _boom)
    assert voice.try_local_fastpath(np.zeros(100, dtype=np.float32)) is None


# -- transcribe_racing : course Groq/local ------------------------------------

def test_racing_uses_local_when_it_wins_and_matches(voice_isolated, monkeypatch):
    async def slow_groq(audio, sr=16000):
        await asyncio.sleep(0.3)
        return "reponse groq (jamais utilisee ici)"

    def fast_local_match(audio, sr=16000):
        return "ouvre la carte"

    monkeypatch.setattr(voice, "transcribe", lambda audio, sr=16000: asyncio.run(slow_groq(audio, sr)))
    monkeypatch.setattr(voice, "try_local_fastpath", fast_local_match)

    result = asyncio.run(voice.transcribe_racing(np.zeros(100, dtype=np.float32)))
    assert result == "ouvre la carte"


def test_racing_falls_back_to_groq_when_local_does_not_match(voice_isolated, monkeypatch):
    def fast_local_no_match(audio, sr=16000):
        return None   # local a fini vite mais n'a rien reconnu

    def instant_groq(audio, sr=16000):
        return "reponse groq reelle"

    monkeypatch.setattr(voice, "transcribe", instant_groq)
    monkeypatch.setattr(voice, "try_local_fastpath", fast_local_no_match)

    result = asyncio.run(voice.transcribe_racing(np.zeros(100, dtype=np.float32)))
    assert result == "reponse groq reelle"


def test_racing_falls_back_to_groq_when_groq_wins_the_race(voice_isolated, monkeypatch):
    def slow_local_match(audio, sr=16000):
        import time
        time.sleep(0.3)
        return "ouvre la carte"   # matcherait, mais arrive trop tard

    def instant_groq(audio, sr=16000):
        return "reponse groq reelle"

    monkeypatch.setattr(voice, "transcribe", instant_groq)
    monkeypatch.setattr(voice, "try_local_fastpath", slow_local_match)

    result = asyncio.run(voice.transcribe_racing(np.zeros(100, dtype=np.float32)))
    assert result == "reponse groq reelle"


def test_racing_never_raises_when_local_prefilter_crashes(voice_isolated, monkeypatch):
    def crashing_local(audio, sr=16000):
        raise RuntimeError("modele local plante")

    def instant_groq(audio, sr=16000):
        return "reponse groq reelle"

    monkeypatch.setattr(voice, "transcribe", instant_groq)
    monkeypatch.setattr(voice, "try_local_fastpath", crashing_local)

    result = asyncio.run(voice.transcribe_racing(np.zeros(100, dtype=np.float32)))
    assert result == "reponse groq reelle"
