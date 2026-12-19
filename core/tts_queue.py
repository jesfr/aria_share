"""
File de priorité TTS pour les annonces HUD — point d'arbitrage unique.

Trois gravités :
  critical : interrompt le TTS en cours (barge-in) et est lue immédiatement.
  warning  : attend la fin du TTS en cours ; jusqu'à _WARNING_MAX en attente,
             lues dans l'ordre (la plus ancienne cède la place) ; expire après
             _WARNING_TTL secondes.
  info     : lue seulement si rien ne parle, sinon abandonnée.

La réponse vocale principale (ask) n'est jamais interrompue, sauf critical.
Le worker est un thread daemon unique, démarré au premier speak_hud().
"""
import asyncio
import logging
import threading
import time

from core import voice

_log = logging.getLogger("tts_queue")

_WARNING_TTL  = 15.0   # s — une warning plus vieille n'est plus pertinente
_CRITICAL_MAX = 3      # file critical bornée (au-delà : abandonnées)
_WARNING_MAX  = 3      # plusieurs valeurs peuvent franchir un seuil en même temps

_lock = threading.Lock()
_wakeup = threading.Event()
_worker: threading.Thread | None = None
_criticals: list[tuple[str, bool]] = []                 # (phrase, local_only)
_warnings: list[tuple[str, float, bool]] = []           # (phrase, entrée, local_only)


def speak_hud(phrase: str, gravite: str = "warning", local_only: bool = False):
    """Annonce arbitrée par gravité (critical | warning | info).

    local_only : phrase issue de la télémétrie — voix locale seulement et
    jamais écrite dans le journal."""
    p = (phrase or "").strip()
    if not p:
        return
    _ensure_worker()

    shown = "<donnees locales>" if local_only else repr(p[:80])
    _log.info(f"TTS mise en file [{gravite}]: {shown}")

    if gravite == "critical":
        with _lock:
            if len(_criticals) < _CRITICAL_MAX:
                _criticals.append((p, local_only))
            else:
                _log.warning(f"TTS critical abandonnée (file pleine): {shown}")
        # Préemption immédiate : coupe la lecture en cours (main ou HUD)
        if voice.is_speaking:
            _log.info(f"TTS critical barge-in: {shown}")
            voice.stop_speaking()
    elif gravite == "info":
        if voice.is_speaking:
            _log.debug(f"TTS info drop (occupé): {shown}")
            return
        with _lock:
            if not _warnings:   # ne passe jamais devant une warning en attente
                _warnings.append((p, time.time(), local_only))
    else:  # warning
        with _lock:
            if not any(entry[0] == p for entry in _warnings):
                _warnings.append((p, time.time(), local_only))
                if len(_warnings) > _WARNING_MAX:
                    _warnings.pop(0)
                    _log.debug("TTS warning la plus ancienne abandonnée")

    _wakeup.set()


def _run():
    while True:
        _wakeup.wait(timeout=0.2)
        _wakeup.clear()

        item = None
        with _lock:
            if _criticals:
                item = ("critical",) + _criticals.pop(0)
            else:
                while _warnings and time.time() - _warnings[0][1] > _WARNING_TTL:
                    _warnings.pop(0)
                    _log.debug("TTS warning expirée")
                if _warnings and not voice.is_speaking:
                    p, _ts, local = _warnings.pop(0)
                    item = ("warning", p, local)
        if item is None:
            continue

        gravite, p, local = item
        if gravite == "critical" and voice.is_speaking:
            voice.stop_speaking()
            time.sleep(0.2)      # laisse la lecture en cours s'arrêter
        voice.clear_stop()       # sinon notre propre lecture s'arrêterait net
        _log.info(f"TTS dispatch [{gravite}]" + ("" if local else f": {p[:80]!r}"))
        try:
            asyncio.run(voice.speak(p, source=f"hud-{gravite}", local_only=local))
        except Exception as e:
            _log.warning(f"TTS HUD error: {e}")


def _ensure_worker():
    global _worker
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_run, daemon=True, name="tts-queue")
        _worker.start()
