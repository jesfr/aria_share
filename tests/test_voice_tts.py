"""
Régression : une génération Kokoro ABANDONNÉE (barge-in survenu pendant la
génération, avant le début de la lecture) ne doit jamais ressurgir et se
jouer après coup — même si `clear_stop()` a depuis été appelé pour laisser
parler un AUTRE appel (file HUD). Bug réel observé en jeu : la même phrase
(ou une phrase déjà remplacée) était entendue deux fois de suite.

Racine : `_play_pcm`/`_speak_edge` jouaient toujours l'audio une fois généré,
sans revérifier qu'un stop_speaking() avait eu lieu entre-temps — le flag
`_speaking_stop` seul ne suffit pas car il peut avoir été réarmé (cleared)
par un AUTRE appelant avant que la génération abandonnée ne se termine.
Fix : `speak()` capture `_stop_epoch` au démarrage et le fait suivre à
`_play_pcm`/`_speak_edge`, qui refusent de jouer si l'époque a changé.
"""
import asyncio

import numpy as np
import pytest

import core.voice as voice


@pytest.fixture
def voice_isolated(monkeypatch):
    """Isole l'état module-level de voice.py entre les tests (pas de fixture globale)."""
    monkeypatch.setattr(voice, "_speaking_count", 0)
    monkeypatch.setattr(voice, "is_speaking", False)
    voice._speaking_stop.clear()
    yield voice


def _install_fakes(monkeypatch, play_log, gen_delay=0.05):
    # Isole du VRAI cache TTS pregenere sur disque (session AM) -- ces tests
    # verifient le garde-fou epoch via un delai de generation artificiel,
    # qu'un cache hit reel (phrase deja pregeneree par tools/pregenerate_tts.py)
    # court-circuiterait silencieusement.
    monkeypatch.setattr(voice, "_load_cached_audio", lambda text: None)

    async def fake_kokoro_generate(text):
        await asyncio.sleep(gen_delay)
        return np.array([ord(c) for c in text[:8]], dtype=np.float32)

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


def _fingerprint(text: str) -> np.ndarray:
    return np.array([ord(c) for c in text[:8]], dtype=np.float32)


def test_abandoned_generation_never_resurfaces(voice_isolated, monkeypatch):
    """
    Reproduction exacte du bug : critical interrompt une reponse dont la
    generation Kokoro est en cours (pas encore en lecture) — sequence
    tts_queue._run() reelle : stop_speaking() -> sleep -> clear_stop() -> speak().
    """
    play_log = []
    _install_fakes(monkeypatch, play_log, gen_delay=0.3)

    async def scenario():
        t_main = asyncio.create_task(voice.speak("Reponse principale en cours."))
        await asyncio.sleep(0.05)          # generation de t_main demarree, pas finie
        voice.stop_speaking()
        await asyncio.sleep(0.05)
        voice.clear_stop()
        await voice.speak("Alerte critique !")
        await asyncio.wait_for(t_main, timeout=2.0)

    asyncio.run(scenario())

    kokoro_plays = [a for engine, a in play_log if engine == "kokoro"]
    assert len(kokoro_plays) == 1, f"un seul segment doit jouer, {len(kokoro_plays)} ont joue"
    assert np.array_equal(kokoro_plays[0], _fingerprint("Alerte critique !")), \
        "seule l'alerte (pas la reponse abandonnee) doit avoir joue"


def test_same_phrase_twice_scenario(voice_isolated, monkeypatch):
    """Variante du bug rapportee par l'utilisateur : la phrase interrompue et
    celle qui la remplace partagent le MEME texte (deux instances de la meme
    alerte HUD qui se chevauchent) — ne doit toujours jouer qu'une fois."""
    play_log = []
    _install_fakes(monkeypatch, play_log, gen_delay=0.3)
    phrase = "Bouclier gauche critique !"

    async def scenario():
        t1 = asyncio.create_task(voice.speak(phrase))
        await asyncio.sleep(0.05)
        voice.stop_speaking()
        await asyncio.sleep(0.05)
        voice.clear_stop()
        await voice.speak(phrase)          # meme texte, nouvelle instance
        await asyncio.wait_for(t1, timeout=2.0)

    asyncio.run(scenario())
    kokoro_plays = [a for engine, a in play_log if engine == "kokoro"]
    assert len(kokoro_plays) == 1, f"la meme phrase ne doit jouer qu'une fois, pas {len(kokoro_plays)}"


def test_normal_speak_not_affected(voice_isolated, monkeypatch):
    """Un speak() normal (aucun barge-in) doit jouer normalement — le garde-fou
    epoch ne doit pas gener le cas non interrompu."""
    play_log = []
    _install_fakes(monkeypatch, play_log, gen_delay=0.01)
    asyncio.run(voice.speak("Tout va bien."))
    assert len(play_log) == 1
    assert play_log[0][0] == "kokoro"


def test_speaking_count_survives_late_finally(voice_isolated, monkeypatch):
    """
    is_speaking ne doit pas etre efface par le `finally` d'un appel ABANDONNE
    pendant qu'un AUTRE appel legitime parle encore (compteur de reference,
    pas un bool nu qui se ferait ecraser par le mauvais appelant).
    """
    play_log = []
    _install_fakes(monkeypatch, play_log, gen_delay=0.3)
    states_during_second_playback = []

    async def fake_play_pcm_tracking(audio, epoch0=None, **kwargs):
        if epoch0 is not None and voice._stop_epoch != epoch0:
            return
        play_log.append(("kokoro", audio))
        # pendant que CE segment "joue", capture l'etat de is_speaking
        states_during_second_playback.append(voice.is_speaking)
        await asyncio.sleep(0.15)   # laisse le temps a l'appel abandonne de finir sa generation

    monkeypatch.setattr(voice, "_play_pcm", fake_play_pcm_tracking)

    async def scenario():
        t1 = asyncio.create_task(voice.speak("Premiere phrase longue a generer."))
        await asyncio.sleep(0.05)
        voice.stop_speaking()
        await asyncio.sleep(0.05)
        voice.clear_stop()
        await voice.speak("Deuxieme phrase.")   # doit rester is_speaking=True pendant qu'elle joue
        await asyncio.wait_for(t1, timeout=2.0)

    asyncio.run(scenario())
    assert states_during_second_playback == [True], \
        f"is_speaking doit rester True pendant la 2e lecture ({states_during_second_playback})"
    assert voice.is_speaking is False, "is_speaking doit finir a False une fois tout termine"


def test_edge_engine_forced_still_works(voice_isolated, monkeypatch):
    """tts_engine='edge' (pas de boucle Kokoro) : le garde-fou epoch ne doit
    pas casser le chemin edge direct."""
    play_log = []
    _install_fakes(monkeypatch, play_log)
    monkeypatch.setattr(voice, "_TTS_ENGINE", "edge")
    asyncio.run(voice.speak("Message via edge."))
    assert play_log == [("edge", "Message via edge.")]
    monkeypatch.setattr(voice, "_TTS_ENGINE", "kokoro")
