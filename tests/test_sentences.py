"""Découpage en phrases : ai._flush_sentences (streaming) et voice._split_sentences."""
import core.voice as voice
from core.ai import _flush_sentences


def test_flush_extracts_complete_sentences():
    sentences, rest = _flush_sentences("Phrase une. Phrase deux. Reste en cours")
    assert sentences == ["Phrase une.", "Phrase deux."]
    assert rest == "Reste en cours"


def test_flush_keeps_incomplete_buffer():
    sentences, rest = _flush_sentences("Pas encore de fin")
    assert sentences == [] and rest == "Pas encore de fin"


def test_flush_does_not_split_decimals():
    sentences, rest = _flush_sentences("Cap sur 2.4 km au nord. Ensuite on verra")
    assert sentences == ["Cap sur 2.4 km au nord."]
    assert rest == "Ensuite on verra"


def test_flush_handles_exclamation_and_accents():
    # Le split exige une MAJUSCULE après la ponctuation : "É" déclenche,
    # " fin" (minuscule) ne déclenche pas — la fin reste dans le buffer
    # (elle sera flushée à la fin du stream).
    sentences, rest = _flush_sentences("Coque critique ! Éjectez-vous. Fin proche.")
    assert sentences == ["Coque critique !", "Éjectez-vous."]
    assert rest == "Fin proche."


def test_split_sentences_three():
    parts = voice._split_sentences("Première phrase. Deuxième phrase. Troisième phrase.")
    assert parts == ["Première phrase.", "Deuxième phrase.", "Troisième phrase."]


def test_split_sentences_single_no_punct():
    assert voice._split_sentences("Phrase unique sans fin") == ["Phrase unique sans fin"]


def test_split_sentences_decimal_not_split():
    assert voice._split_sentences("Cap sur 2.4 km. Ensuite atterrissage.") == \
        ["Cap sur 2.4 km.", "Ensuite atterrissage."]
