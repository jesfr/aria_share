import asyncio
import logging
import re
import tempfile
import time
import os
import io
import wave
import threading
import sounddevice as sd
import numpy as np
import edge_tts
import pygame
import soundfile as sf
from groq import Groq
from core import config
from dotenv import load_dotenv
load_dotenv()

_log = logging.getLogger("voice")

_groq = None
_kokoro = None

# Meme regle de decoupage que ai._flush_sentences (dupliquee : pas de dependance voice->ai)
_SENT_SPLIT = re.compile(r'(?<=[.!?…])\s+(?=[A-ZÀÂÇÉÈÊËÎÏÔÙÛÜ“«])')


def _split_sentences(text: str) -> list[str]:
    """Decoupe un texte en phrases. Texte sans ponctuation -> [texte]."""
    parts = [p.strip() for p in _SENT_SPLIT.split(text) if p.strip()]
    return parts or [text]

# Barge-in : mis à True par stop_speaking() pour interrompre le TTS en cours
_speaking_stop = threading.Event()
_pygame_lock = threading.Lock()
_stop_epoch = 0   # incrémenté à chaque stop_speaking() — permet à speak_from_queue
                  # de détecter un barge-in même si le flag a été réarmé entre-temps


def stop_speaking():
    """Interrompt immédiatement le TTS en cours (barge-in)."""
    global _stop_epoch
    _stop_epoch += 1
    _speaking_stop.set()
    try:
        sd.stop()
    except Exception:
        pass
    try:
        _init_pygame()
        pygame.mixer.music.stop()
    except Exception:
        pass


def clear_stop():
    """
    Réarme le TTS après un barge-in volontaire (file HUD : couper la lecture
    en cours pour parler à sa place). Sans ce clear, la phrase suivante
    s'arrêterait net sur le flag encore levé.
    """
    _speaking_stop.clear()


# Mute (bouton overlay) : coupe TOUT le vocal ARIA (réponse + alertes HUD),
# les deux passent par speak() -- un seul point de coupe suffit.
_muted = False


def set_muted(muted: bool):
    global _muted
    _muted = muted
    if muted:
        stop_speaking()   # coupe aussi ce qui est en train de parler


def is_muted() -> bool:
    return _muted


def toggle_mute() -> bool:
    set_muted(not _muted)
    return _muted

def _get_groq() -> Groq:
    global _groq
    if _groq is None:
        _groq = Groq()
    return _groq

def _init_pygame():
    """Initialise pygame.mixer si ce n'est pas déjà fait (thread-safe)."""
    with _pygame_lock:
        if not pygame.mixer.get_init():
            pygame.mixer.init()

def record_audio(
    stop_event,
    sample_rate: int = 16000,
    max_duration: float = 30.0,
) -> np.ndarray:
    """
    Enregistre tant que stop_event n'est pas set (bouton maintenu).
    S'arrête automatiquement après max_duration secondes.
    """
    chunk = int(sample_rate * 0.05)  # 50ms par chunk
    max_chunks = int(max_duration * sample_rate / chunk)
    frames = []

    with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
        for _ in range(max_chunks):
            if stop_event.is_set():
                break
            data, _ = stream.read(chunk)
            frames.append(data.copy())

    if not frames:
        _log.debug("record_audio: 0 frame capture (relachement immediat de la touche)")
        return np.array([], dtype="float32")
    audio = np.concatenate(frames).flatten()
    # Duree reellement tenue, utile pour corréler une future hallucination
    # Whisper (cf _HALLUCINATION_PHRASES) à un appui trop court (rebond de
    # bouton) plutot que de deviner sans donnee.
    _log.debug(f"record_audio: {len(audio) / sample_rate:.2f}s captures")
    return audio


def _numpy_to_wav_bytes(audio: np.ndarray, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        pcm = (audio * 32767).astype(np.int16)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


# Phrases que Whisper hallucine sur du silence/bruit ambiant (aucune vraie
# parole) au lieu de retourner un texte vide. "Sous-titrage Société
# Radio-Canada" est confirmee : 24 occurrences dans data/aria.log en
# conditions reelles, toujours suivie d'un "Je ne comprends pas ta demande."
# -- vraisemblablement un appui (touche ou bouton joystick, cf
# config.json::joystick_binding) sans parole derriere. Liste volontairement
# restreinte a ce qui est confirme en usage reel (meme discipline que
# _fix_ocr_digit_confusion sur les zones HUD) -- a completer depuis aria.log
# si d'autres hallucinations apparaissent plutot que d'en deviner d'autres
# a l'avance.
_HALLUCINATION_PHRASES = {
    "sous-titrage société radio-canada",
    "sous-titrage societe radio-canada",
}


def _is_hallucination(text: str) -> bool:
    return text.strip().lower().rstrip(".!? ") in _HALLUCINATION_PHRASES


GROQ_STT_MODEL = "whisper-large-v3"

# Vocabulaire du jeu donne a Whisper pour qu'il l'ecrive correctement
STT_VOCABULARY = (
    "Star Citizen, vaisseau, aUEC, UEC, quantum drive, QD, mobiGlas, SCU, "
    "Cutlass Black, Freelancer, Caterpillar, Constellation Taurus, RAFT, Hull C, "
    "Avenger Titan, Aurora MR, Hammerhead, Carrack, Reclaimer, Prospector, "
    "Hurston, Lorville, ArcCorp, Area18, microTech, New Babbage, Crusader, "
    "Orison, Stanton, Pyro, Nyx, Levski, Port Tressler, Seraphim Station, "
    "commodité, mining, raffinage, trading, bounty, PvP, multicrew, armure, "
    "composant, bouclier, réacteur, moteur quantique, postcombustion, afterburner, "
    "amarrage, docking, VTOL, éjection, vision nocturne, ping, scanner, MFD"
)


def use_groq_stt() -> bool:
    """Groq si une cle est presente et que le reglage ne force pas ce PC."""
    if config.load().get("stt_engine", "auto") == "local":
        return False
    return bool(os.environ.get("GROQ_API_KEY"))


def transcribe(audio: np.ndarray, sample_rate: int = 16000) -> str:
    """Voix -> texte : Groq si possible, sinon (ou si Groq echoue) sur ce PC."""
    if audio is None or len(audio) == 0:
        return ""
    if use_groq_stt():
        try:
            return _transcribe_groq(audio, sample_rate)
        except Exception as e:
            _log.warning(f"Groq indisponible ({type(e).__name__}) : transcription sur ce PC")
    text = transcribe_local(audio, sample_rate)
    if _is_hallucination(text):
        _log.info(f"Transcription ignoree (hallucination Whisper connue): '{text}'")
        return ""
    return text


def _transcribe_groq(audio: np.ndarray, sample_rate: int) -> str:
    wav_bytes = _numpy_to_wav_bytes(audio, sample_rate)

    client = _get_groq()
    transcription = client.audio.transcriptions.create(
        file=("audio.wav", wav_bytes, "audio/wav"),
        model=GROQ_STT_MODEL,
        language="fr",
        response_format="text",
        prompt=STT_VOCABULARY,
    )
    # Facture par Groq des que la requete aboutit, y compris quand le texte est
    # ensuite ecarte (hallucination) -- comptabilise avant le filtre.
    try:
        from core import usage
        usage.record_groq(len(audio) / sample_rate, model=GROQ_STT_MODEL)
    except Exception as e:
        _log.debug(f"usage groq: {e}")
    text = transcription.strip() if isinstance(transcription, str) else ""
    if _is_hallucination(text):
        _log.info(f"Transcription ignoree (hallucination Whisper connue): '{text}'")
        return ""
    return text


# -- Pre-filtre STT local (faster-whisper, session AM, revue externe) -------
# Groq coute ~300-800ms d'aller-retour reseau meme pour un fast-path censement
# instantane ("ouvre la carte"). Piste : transcrire aussi localement en
# parallele, et agir immediatement si ce texte local matche DEJA un fast-path
# connu -- sinon attendre Groq comme avant (aucune regression possible).
#
# Precision mesuree reellement (round-trip Piper -> faster-whisper, modele
# "base", CPU, sur du francais court type commande vocale) : correcte sur
# les phrases completes ("ouvre la carte", "quel est le raccourci pour
# ejecter"), mais PAS fiable sur les mots isoles/acronymes ("inventaire" ->
# "Aventaire", "F1" -> "les fins", "mobiglass" -> garbled). D'ou la regle
# stricte ci-dessous : le texte local n'est JAMAIS utilise tel quel comme
# reponse finale, seulement s'il matche EXACTEMENT un motif fast-path deja
# reconnu par core.ai (meme fonctions que le chemin normal, zero
# reimplementation) -- une mauvaise transcription locale echoue juste a
# matcher, ce qui retombe silencieusement sur Groq sans aucun risque
# d'action incorrecte.
_whisper_local_model = None
_whisper_local_lock = threading.Lock()


def _get_local_whisper():
    global _whisper_local_model
    with _whisper_local_lock:   # le prechargement et la premiere phrase se croisent
        if _whisper_local_model is None:
            from faster_whisper import WhisperModel
            size = config.load().get("local_whisper_model") or "small"
            _whisper_local_model = WhisperModel(size, device="cpu", compute_type="int8")
    return _whisper_local_model


def preload_local_whisper():
    """Precharge faster-whisper en arriere-plan (meme pattern que preload_kokoro())."""
    import threading
    def _load():
        try:
            _get_local_whisper()
        except Exception as e:
            _log.debug(f"preload Whisper local indisponible: {e}")
    threading.Thread(target=_load, daemon=True).start()


def transcribe_local(audio: np.ndarray, sample_rate: int = 16000) -> str:
    """
    Transcription locale (faster-whisper, CPU). `audio` doit deja etre a
    `sample_rate` Hz (pas de resampling ici) -- faster-whisper ne resample
    PAS automatiquement, verifie reellement : un array a un autre taux passe
    tel quel donne une transcription fortement degradee. record_audio()
    produit deja du 16kHz, donc aucune conversion necessaire en usage normal.
    Leve une exception si faster-whisper n'est pas installe ou le modele
    indisponible -- a l'appelant de decider du repli (voir try_local_fastpath).
    """
    if audio is None or len(audio) == 0:
        return ""
    model = _get_local_whisper()
    segments, _info = model.transcribe(audio, language="fr", beam_size=1, vad_filter=True,
                                       initial_prompt=STT_VOCABULARY)
    return " ".join(s.text for s in segments).strip()


def try_local_fastpath(audio: np.ndarray, sample_rate: int = 16000) -> str | None:
    """
    Transcrit localement et ne retourne le texte QUE s'il matche deja un
    fast-path connu de core.ai (commande connue, touche directe, mot-cle
    vocal configure) -- jamais utilise comme reponse finale. Toute erreur
    (faster-whisper absent, modele indisponible, transcription qui plante)
    -> None silencieusement, degrade gracieusement vers Groq (aucune
    regression possible, feature strictement additive).
    """
    try:
        text = transcribe_local(audio, sample_rate)
    except Exception as e:
        _log.debug(f"try_local_fastpath: transcription locale indisponible ({e})")
        return None
    if not text:
        return None
    from core import ai as _ai
    if (_ai.extract_known_command(text) or _ai.extract_direct_key(text)
            or _ai.extract_vocal_command(text)):
        return text
    return None


async def transcribe_racing(audio: np.ndarray, sample_rate: int = 16000) -> str:
    """
    Course Groq/local (session AM) : demarre les deux en parallele. Si le
    local termine en premier ET matche un fast-path connu, retourne
    immediatement ce texte (Groq continue en tache de fond, resultat
    ignore). Sinon (Groq termine en premier, ou le local ne matche rien),
    attend/retourne Groq comme avant -- comportement historique inchange
    dans tous les cas ou le pre-filtre n'aide pas.
    """
    if not use_groq_stt():   # tout se fait deja sur ce PC : pas de course
        return await asyncio.to_thread(transcribe, audio, sample_rate)
    groq_task  = asyncio.ensure_future(asyncio.to_thread(transcribe, audio, sample_rate))
    local_task = asyncio.ensure_future(asyncio.to_thread(try_local_fastpath, audio, sample_rate))
    try:
        done, _pending = await asyncio.wait({groq_task, local_task}, return_when=asyncio.FIRST_COMPLETED)
        if local_task in done:
            try:
                local_match = local_task.result()
            except Exception:
                local_match = None
            if local_match:
                return local_match
        return await groq_task
    finally:
        if not groq_task.done():
            groq_task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
        if not local_task.done():
            local_task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)


def _patch_loguru():
    """Patch loguru pour accepter les messages None (misaki/Kokoro bug threading)."""
    try:
        import loguru as _lu
        _orig = _lu.logger.log
        def _safe_log(level, msg, *a, **kw):
            if msg is None:
                msg = ""
            return _orig(level, msg, *a, **kw)
        _lu.logger.log = _safe_log
    except Exception:
        pass


def _get_kokoro():
    global _kokoro
    if _kokoro is None:
        import warnings, sys, os as _os
        _os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
        # pythonw.exe : sys.stderr est None → kokoro/__init__.py plante sur logger.add(sys.stderr)
        _fake_stderr = sys.stderr is None
        if _fake_stderr:
            sys.stderr = open(_os.devnull, "w")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                from kokoro import KPipeline
                _kokoro = KPipeline(lang_code='f', repo_id='hexgrad/Kokoro-82M')
        finally:
            if _fake_stderr:
                sys.stderr.close()
                sys.stderr = None
    return _kokoro


def preload_kokoro():
    """Précharge Kokoro en arrière-plan au démarrage."""
    import threading
    def _load():
        try:
            _get_kokoro()
        except Exception:
            pass
    threading.Thread(target=_load, daemon=True).start()


# -- Cache TTS pre-genere (session AM, revue externe) -----------------------
# Le set de phrases d'alerte HUD est fini et connu a l'avance ("Bouclier
# avant critique", "Carburant quantique bas", "Profil HUD X charge"...).
# tools/pregenerate_tts.py les genere en Kokoro hors jeu ; ici on ne fait
# que LIRE le cache si present -- latence quasi nulle et zero CPU pendant
# le combat, exactement le moment ou Kokoro sature (pics de cycle HUD
# observes a 2-3.5s, session Y). La generation live reste le chemin normal
# pour tout texte non pregenere (reponses IA, jamais fixes a l'avance).
def _tts_cache_dir():
    from core import config
    d = config.data_dir() / "tts_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _tts_cache_key(text: str) -> str:
    import hashlib
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def _load_cached_audio(text: str) -> np.ndarray | None:
    path = _tts_cache_dir() / f"{_tts_cache_key(text)}.npy"
    if not path.exists():
        return None
    try:
        return np.load(path)
    except Exception as e:
        _log.debug(f"TTS cache lecture [{text[:40]!r}]: {e}")
        return None


async def _kokoro_generate(text: str) -> np.ndarray:
    """
    Genere l'audio Kokoro SANS le jouer — c'est cette partie (CPU-bound) qui
    doit porter le timeout, pas la lecture. Duree loggee en INFO pour mesurer
    la courbe reelle en jeu (session Y).
    """
    pipeline = _get_kokoro()

    def _generate():
        import warnings
        chunks = []
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for _, _, audio in pipeline(text, voice='ff_siwis'):
                arr = audio.numpy() if hasattr(audio, 'numpy') else audio
                chunks.append(arr)
        return np.concatenate(chunks) if chunks else np.array([], dtype="float32")

    t0 = time.perf_counter()
    audio = await asyncio.to_thread(_generate)
    dt = time.perf_counter() - t0
    _log.info(f"Kokoro gen {dt:.1f}s / {len(text)} car. ({len(audio)/24000:.1f}s audio)")
    return audio


# -- Piper (ONNX, evalue comme alternative a Kokoro, session AM) ------------
# Suite a une revue externe : Kokoro tire tout PyTorch (lourd, requirements.txt
# le note deja "tire torch") -- Piper utilise ONNX Runtime, beaucoup plus
# leger, cense mieux resister a la contention CPU en jeu (source des pics de
# cycle HUD a 2-3.5s deja observes). Verifie installable et fonctionnel dans
# cet environnement (pip install piper-tts + voix fr_FR-siwis-medium
# telechargee reellement) : generation mesuree 0.05-0.09s/phrase une fois le
# modele charge, comparable a Kokoro une fois rechauffe hors contention.
# L'ecart attendu sous contention CPU reelle en jeu n'est PAS verifiable
# ici (pas de Star Citizen dans cet environnement) -- integre comme moteur
# **optionnel** (tts_engine: "piper" dans config.json), le defaut/comportement
# "auto" existant reste inchange tant que ce n'est pas confirme a l'oreille
# en conditions reelles.
_PIPER_SAMPLE_RATE = 22050
_piper_voice = None


def _get_piper_voice_path():
    from core import config
    return config.data_dir() / "piper_voices" / "fr_FR-siwis-medium.onnx"


def _get_piper_voice():
    global _piper_voice
    if _piper_voice is None:
        from piper import PiperVoice
        model_path = _get_piper_voice_path()
        if not model_path.exists():
            raise RuntimeError(
                f"Modele Piper introuvable ({model_path}) -- executer "
                "`python -m piper.download_voices fr_FR-siwis-medium` puis deplacer "
                "fr_FR-siwis-medium.onnx(.json) dans ce dossier (hors du dossier projet)."
            )
        _piper_voice = PiperVoice.load(str(model_path))
    return _piper_voice


def preload_piper():
    """Precharge Piper en arriere-plan, meme pattern que preload_kokoro()."""
    import threading
    def _load():
        try:
            _get_piper_voice()
        except Exception as e:
            _log.debug(f"preload Piper: {e}")
    threading.Thread(target=_load, daemon=True).start()


async def _piper_generate(text: str) -> np.ndarray:
    """Genere l'audio Piper SANS le jouer -- meme contrat que _kokoro_generate
    (float32 mono normalise [-1,1]), pour reutiliser _play_pcm/le cache/le
    meme mecanisme de timeout tel quel."""
    def _generate():
        pv = _get_piper_voice()
        raw = b"".join(c.audio_int16_bytes for c in pv.synthesize(text))
        pcm16 = np.frombuffer(raw, dtype=np.int16)
        return pcm16.astype(np.float32) / 32768.0

    t0 = time.perf_counter()
    audio = await asyncio.to_thread(_generate)
    dt = time.perf_counter() - t0
    _log.info(f"Piper gen {dt:.2f}s / {len(text)} car. ({len(audio)/_PIPER_SAMPLE_RATE:.1f}s audio)")
    return audio


async def _play_pcm(audio: np.ndarray, epoch0: int | None = None, samplerate: int = 24000):
    """
    Joue un buffer PCM via sounddevice, interruptible (barge-in).
    samplerate : 24000 pour Kokoro (defaut, inchange), 22050 pour Piper
    (session AM) — chaque moteur a son propre taux d'echantillonnage natif.
    epoch0, si fourni : une generation ABANDONNEE (barge-in survenu pendant
    qu'on generait l'audio, avant meme d'entamer la lecture) ne doit jamais
    ressurgir et se jouer en retard — meme si _speaking_stop a ete efface
    depuis par un clear_stop() destine a un AUTRE utterance (ex: la file
    HUD qui reveille la parole apres avoir coupe la reponse en cours).
    Verifier uniquement le flag ici serait insuffisant : il peut etre a
    nouveau "non arme" au moment ou cette generation tardive se termine.
    """
    if len(audio) == 0:
        return
    if epoch0 is not None and _stop_epoch != epoch0:
        return   # supersede pendant la generation -> on abandonne silencieusement
    # sounddevice est thread-safe contrairement à pygame.mixer.music
    sd.play(audio, samplerate=samplerate)
    while sd.get_stream().active and not _speaking_stop.is_set():
        await asyncio.sleep(0.05)
    if _speaking_stop.is_set():
        sd.stop()
    else:
        sd.wait()


async def _speak_edge(text: str, epoch0: int | None = None):
    """Meme garde-fou epoch que _play_pcm : communicate.save() est un point
    d'attente reseau non-protege, une generation abandonnee ne doit pas
    ressurgir apres coup (voir _play_pcm)."""
    _init_pygame()
    communicate = edge_tts.Communicate(text, "fr-FR-HenriNeural")
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        tmp_path = f.name
    try:
        await communicate.save(tmp_path)
    except BaseException:
        # Echec reseau (ex. 403 Microsoft, 2026-10-10) : ne pas laisser un
        # .mp3 vide par synthese ratee dans le dossier temporaire.
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    if epoch0 is not None and _stop_epoch != epoch0:
        os.unlink(tmp_path)
        return
    pygame.mixer.music.load(tmp_path)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy() and not _speaking_stop.is_set():
        await asyncio.sleep(0.05)
    if _speaking_stop.is_set():
        pygame.mixer.music.stop()
    pygame.mixer.music.unload()
    os.unlink(tmp_path)


_TTS_ENGINE = "kokoro"  # "kokoro" | "edge" | "auto" (edge si SC tourne, kokoro sinon)
_last_tts_used = "?"    # moteur réellement utilisé lors du dernier speak()
is_speaking = False     # True pendant qu'un speak() est actif (consulté par tts_queue)

# Compteur de reference (pas un simple bool) : un appel speak() ABANDONNE
# (barge-in survenu pendant sa generation, cf. epoch0 dans speak()) peut
# encore executer son `finally` APRES qu'un autre speak() ait legitimement
# commence a parler. Avec un bool nu, ce finally tardif effacerait
# is_speaking a tort pendant que l'autre parle reellement. Le compteur
# ne repasse a False que quand PLUS AUCUN speak() n'est en vol.
_speaking_count = 0
_speaking_count_lock = threading.Lock()


def _speaking_enter():
    global _speaking_count, is_speaking
    with _speaking_count_lock:
        _speaking_count += 1
        is_speaking = True


def _speaking_exit():
    global _speaking_count, is_speaking
    with _speaking_count_lock:
        _speaking_count = max(0, _speaking_count - 1)
        is_speaking = _speaking_count > 0

# -- Disjoncteur edge-tts (2026-10-11) ---------------------------------------
# Depuis le 2026-10-10 le service Edge TTS de Microsoft repond 403 a TOUTES les
# requetes depuis l'Europe (edge-tts 7.2.8, derniere version publiee, meme
# erreur sur des installations independantes -- rany2/edge-tts#490 ; endpoint
# et algorithme de jeton en cours de migration cote Microsoft, pas de correctif
# amont). Avant ce disjoncteur, le mode "auto" (edge des que Star Citizen
# tourne) laissait ARIA TOTALEMENT MUETTE : l'erreur remontait a speak(), etait
# loggee par les appelants, et plus rien n'etait lu. Apres un echec edge, on
# bascule sur la voix locale (Kokoro) et on ne reessaie edge qu'apres
# _EDGE_RETRY_AFTER_S (un service qui revient est retrouve tout seul, sans
# relancer ARIA ni spammer le service en panne a chaque phrase).
_EDGE_RETRY_AFTER_S = 600.0
_edge_down_until = 0.0


def _edge_is_down() -> bool:
    return time.time() < _edge_down_until


def _mark_edge_down(err: BaseException):
    global _edge_down_until
    first = not _edge_is_down()
    _edge_down_until = time.time() + _EDGE_RETRY_AFTER_S
    if first:
        _log.warning(f"edge-tts indisponible ({type(err).__name__}: {str(err)[:100]}) "
                     f"-- voix locale (Kokoro) pendant {int(_EDGE_RETRY_AFTER_S // 60)} min")


def set_tts_engine(engine: str):
    global _TTS_ENGINE, _edge_down_until
    _TTS_ENGINE = engine
    _edge_down_until = 0.0   # changer de moteur dans Parametres = nouvel essai edge immediat


# -- Mode auto : Kokoro sature le CPU quand SC tourne (timeouts observés en jeu)
_GAME_PROCESS   = "starcitizen.exe"
_GAME_CHECK_TTL = 30.0   # s entre deux scans de la liste des process
_game_running   = False
_game_check_ts  = 0.0


def _is_game_running() -> bool:
    """True si StarCitizen.exe tourne. Cache 30 s (le scan psutil coûte)."""
    global _game_running, _game_check_ts
    now = time.time()
    if now - _game_check_ts < _GAME_CHECK_TTL:
        return _game_running
    _game_check_ts = now
    try:
        import psutil
        _game_running = any(
            (p.info.get("name") or "").lower() == _GAME_PROCESS
            for p in psutil.process_iter(["name"])
        )
    except Exception as e:
        _log.warning(f"detection jeu impossible ({e}) — mode auto = kokoro")
        _game_running = False
    return _game_running


def _resolve_engine() -> str:
    """Traduit le choix config en moteur effectif ('auto' dépend du jeu).
    Un edge-tts en panne recente (disjoncteur, cf. _mark_edge_down) est remplace
    par Kokoro tant que le delai de nouvel essai n'est pas ecoule."""
    if _TTS_ENGINE == "auto":
        engine = "edge" if _is_game_running() else "kokoro"
    else:
        engine = _TTS_ENGINE
    if engine == "edge" and _edge_is_down():
        return "kokoro"
    return engine


def _play_beep(freq: int, duration_ms: int = 80):
    """Génère et joue un bip sinus court via pygame.mixer.Sound (non-bloquant)."""
    try:
        _init_pygame()
        sr = 22050
        n = int(sr * duration_ms / 1000)
        t = np.linspace(0, duration_ms / 1000, n, False)
        data = (0.25 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        fade = max(1, n // 8)
        data[:fade] *= np.linspace(0, 1, fade)
        data[-fade:] *= np.linspace(1, 0, fade)
        pcm = (data * 32767).astype(np.int16)
        stereo = np.column_stack([pcm, pcm])
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(stereo.tobytes())
        buf.seek(0)
        pygame.mixer.Sound(buf).play()
    except Exception:
        pass


def beep_start():
    """Bip 880 Hz — début écoute (PTT pressé)."""
    _play_beep(880, 80)


def beep_end():
    """Bip 440 Hz — fin écoute (PTT relâché)."""
    _play_beep(440, 80)


async def speak(text: str, voice: str = "", source: str = "?", local_only: bool = False):
    """
    Lit `text` avec le moteur configuré ("auto" → edge si SC tourne).
    Kokoro/Piper : phrase par phrase — le timeout 15 s porte sur la GÉNÉRATION
    d'UNE phrase (le multi-alert envoie 2-3 phrases d'un bloc, et une lecture
    en cours ne doit jamais être coupée par le timeout). Premier échec →
    edge-tts pour le reste du texte (la contention CPU ne va pas disparaître
    entre deux phrases). Piper (session AM, `tts_engine: "piper"`) est un
    moteur local **optionnel** évalué comme alternative à Kokoro (ONNX,
    plus léger — voir `_piper_generate`) ; le cache pré-généré (`tools/
    pregenerate_tts.py`) est spécifique à Kokoro, ignoré pour Piper.

    epoch0 capture _stop_epoch au demarrage : toute generation encore en vol
    quand un stop_speaking() survient est abandonnee, meme si _speaking_stop
    a ete efface depuis (clear_stop()) pour laisser parler un AUTRE appel —
    sinon une phrase "coupee" peut ressurgir en retard une fois sa generation
    terminee et se rejouer par-dessus/juste apres ce qui a pris sa place
    (bug reel observe en jeu : meme phrase entendue deux fois de suite).

    `local_only` (v2, telemetrie) : le texte contient des donnees du jeu que la
    licence CIG interdit d'envoyer en ligne. Voix locale uniquement (Kokoro,
    ou Piper si c'est le moteur choisi) : jamais edge-tts, meme en repli ; en
    cas d'echec on reste muet. Le texte n'est pas journalise.

    `source` (session AH, diagnostic "2 voix simultanees") : identifie
    l'appelant dans les logs ("reponse" | "hud-critical" | "hud-warning" |
    "hud-info" | ...) — permet de retracer apres coup quelle voix a dit quoi
    et quand sans avoir a reproduire le bug en direct.
    """
    shown = "<donnees locales>" if local_only else repr(text[:80])
    if _muted:
        _log.debug(f"TTS ignore (mute) [{source}]: {shown}")
        return
    global _last_tts_used
    if local_only:
        engine = "piper" if _TTS_ENGINE == "piper" else "kokoro"
    else:
        engine = _resolve_engine()
    t_start = time.time()
    _log.info(f"TTS debut [{source}] engine={engine} is_speaking_avant={is_speaking}: {shown}")
    _speaking_enter()
    epoch0 = _stop_epoch
    try:
        if engine == "edge":
            _last_tts_used = "edge(auto)" if _TTS_ENGINE == "auto" else "edge"
            try:
                await _speak_edge(text, epoch0)
                return
            except Exception as _e:
                if _stop_epoch != epoch0:
                    return   # lecture abandonnee (barge-in) : rien a rattraper
                # Service Microsoft en panne (403 depuis le 2026-10-10) ou reseau
                # coupe : ne PAS rester muet -- on lit quand meme cette phrase
                # avec la voix locale, et le disjoncteur evite de retenter edge
                # a chaque phrase pendant _EDGE_RETRY_AFTER_S.
                _mark_edge_down(_e)
                engine = "kokoro"

        is_piper = (engine == "piper")
        generate = _piper_generate if is_piper else _kokoro_generate
        samplerate = _PIPER_SAMPLE_RATE if is_piper else 24000

        fell_back = False
        for sentence in _split_sentences(text):
            if _stop_epoch != epoch0:
                break
            if not fell_back:
                try:
                    # Cache pre-genere : specifique a Kokoro (tools/pregenerate_tts.py)
                    cached = None if is_piper else _load_cached_audio(sentence)
                    if cached is not None:
                        _log.debug(f"TTS cache hit [{source}]")
                        audio = cached
                    else:
                        audio = await asyncio.wait_for(generate(sentence), timeout=15.0)
                    await _play_pcm(audio, epoch0, samplerate=samplerate)
                    continue
                except asyncio.TimeoutError:
                    if local_only:
                        _log.warning(f"{engine} timeout : annonce locale non lue")
                        break
                    _log.warning(f"{engine} timeout, fallback edge-tts pour la suite")
                    _last_tts_used = "edge(timeout)"
                except Exception as _e:
                    if local_only:
                        _log.warning(f"{engine} erreur ({type(_e).__name__}) : annonce locale non lue")
                        break
                    _log.warning(f"{engine} erreur ({type(_e).__name__}: {_e}), "
                                 "fallback edge-tts pour la suite", exc_info=True)
                    _last_tts_used = "edge(err)"
                fell_back = True
            if _stop_epoch != epoch0:
                break
            await _speak_edge(sentence, epoch0)
        if not fell_back:
            _last_tts_used = engine
    finally:
        _speaking_exit()
        abandoned = _stop_epoch != epoch0
        _log.info(f"TTS fin [{source}] {time.time()-t_start:.1f}s engine={_last_tts_used}"
                  f"{' ABANDONNE' if abandoned else ''}: {shown}")


async def speak_from_queue(queue: asyncio.Queue):
    """
    Consomme la queue de phrases produite par ask() en mode streaming.
    Chaque phrase est lue dès qu'elle est disponible.
    None en sentinelle de fin. Respecte stop_speaking() (barge-in).

    Barge-in EN ENTREE (session AH, diagnostic "2 voix simultanees") : si
    une lecture est deja en cours (alerte HUD ou reponse precedente pas
    encore terminee) au moment ou une NOUVELLE reponse commence, on la coupe
    d'abord — une question deliberee du joueur doit toujours passer devant,
    jamais se superposer. Rien ne faisait ca avant : speak_from_queue()
    demarrait inconditionnellement, pouvant chevaucher une alerte HUD encore
    en train de parler (bug distinct de la generation abandonnee qui
    ressurgit — ici les DEUX lectures sont legitimes, juste non coordonnees).
    """
    import logging
    _log = logging.getLogger("voice.stream")
    if is_speaking:
        _log.info("TTS reponse: barge-in sur lecture en cours (HUD ou reponse precedente)")
        stop_speaking()
        await asyncio.sleep(0.2)
    _speaking_stop.clear()  # Reset au début de chaque réponse TTS
    epoch0 = _stop_epoch    # tout stop_speaking() ultérieur invalide cette réponse
    while True:
        sentence = await queue.get()
        if sentence is None:
            break
        if _speaking_stop.is_set() or _stop_epoch != epoch0:
            # Barge-in actif (même si le flag a déjà été réarmé par la file
            # HUD) : vide la queue et arrête
            while True:
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            break
        s = sentence.strip()
        if s:
            _log.debug(f"TTS stream: '{s[:60]}'")
            try:
                await speak(s, source="reponse")
            except Exception as e:
                _log.error(f"TTS stream erreur: {e}")
