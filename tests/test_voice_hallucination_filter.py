"""
Filtre des hallucinations Whisper sur silence/bruit ambiant : Groq
retourne parfois un texte plausible mais totalement halluciné au lieu
d'une chaine vide quand aucune vraie parole n'a ete captee. Confirme en
conditions reelles (data/aria.log, 24 occurrences de la meme phrase,
toujours suivies de "Je ne comprends pas ta demande.").
"""
import numpy as np
import pytest

import core.voice as voice


@pytest.fixture(autouse=True)
def _groq_key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fausse_cle_000")


def _fake_groq_response(text: str):
    class _Resp:
        def strip(self):
            return text
    return _Resp()


def test_transcribe_filters_confirmed_hallucination(monkeypatch):
    monkeypatch.setattr(voice, "_get_groq", lambda: type(
        "C", (), {"audio": type("A", (), {"transcriptions": type("T", (), {
            "create": staticmethod(lambda **kw: "Sous-titrage Société Radio-Canada")
        })()})()}
    )())
    result = voice.transcribe(np.zeros(1600, dtype=np.float32))
    assert result == ""


def test_transcribe_filter_is_case_and_punctuation_insensitive(monkeypatch):
    monkeypatch.setattr(voice, "_get_groq", lambda: type(
        "C", (), {"audio": type("A", (), {"transcriptions": type("T", (), {
            "create": staticmethod(lambda **kw: "sous-titrage société radio-canada.")
        })()})()}
    )())
    result = voice.transcribe(np.zeros(1600, dtype=np.float32))
    assert result == ""


def test_transcribe_keeps_real_text_unaffected(monkeypatch):
    monkeypatch.setattr(voice, "_get_groq", lambda: type(
        "C", (), {"audio": type("A", (), {"transcriptions": type("T", (), {
            "create": staticmethod(lambda **kw: "ouvre la carte")
        })()})()}
    )())
    result = voice.transcribe(np.zeros(1600, dtype=np.float32))
    assert result == "ouvre la carte"


def test_is_hallucination_matches_known_phrase():
    assert voice._is_hallucination("Sous-titrage Société Radio-Canada")
    assert voice._is_hallucination("  sous-titrage société radio-canada  ")


def test_is_hallucination_does_not_match_real_commands():
    assert not voice._is_hallucination("ouvre la carte")
    assert not voice._is_hallucination("quel est le raccourci pour éjecter")
    assert not voice._is_hallucination("")


def test_record_audio_returns_empty_on_immediate_release(monkeypatch):
    import threading

    class _FakeStream:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def read(self, n):
            return np.zeros((n, 1), dtype=np.float32), None

    monkeypatch.setattr(voice.sd, "InputStream", lambda **kw: _FakeStream())
    stop_event = threading.Event()
    stop_event.set()  # deja relache avant meme le premier chunk
    result = voice.record_audio(stop_event)
    assert len(result) == 0
