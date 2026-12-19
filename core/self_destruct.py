"""
Gestionnaire d'autodestruction du vaisseau pour ARIA (session AS).
Maintient l'état du compte à rebours, la résolution des temps par profil de
vaisseau (données Star Citizen officielles VHCL_SelfDestruct_Xs), les annonces
vocales et les notifications synchronisées vers l'overlay PC et le Xeneon Edge.
"""
import re
import time
import json
import asyncio
import threading
from pathlib import Path
from typing import Optional, Callable

from core.logger import log

_log = log("self_destruct")

# Base de données des temps officiels SC (chargée depuis game_data/ships_loadout_flat.csv)
_SHIP_DESTRUCT_DB: dict[str, int] = {}
_DB_LOADED = False

# Fallbacks par famille de vaisseaux si le CSV n'est pas trouvé
_FAMILY_DEFAULTS = [
    # 120s : Capitaux
    (re.compile(r"\b(javelin|idris)\b", re.I), 120),
    # 80s : Sub-capitaux & très gros vaisseaux
    (re.compile(r"\b(890|890jump|polaris|reclaimer|redeemer|nautilus)\b", re.I), 80),
    # 60s : Gros vaisseaux multi-crew (plusieurs ponts)
    (re.compile(r"\b(c2|m2|a2|hercules|starlifter|caterpillar|hammerhead|400i|hull_c|carrack)\b", re.I), 60),
    # 45s : Industriels moyens / gros
    (re.compile(r"\b(mole|starfarer|starlancer|srv|600i|clipper|syulen)\b", re.I), 45),
    # 20s : Chasseurs lourds / moyens spécifiques (le temps d'éjection)
    (re.compile(r"\b(f8|f8c|lightning|hornet|f7a|f7c|heartseeker|wildfire|sabre_raven|raven|fury|x1)\b", re.I), 20),
    # 10s : Snubs, intercepteurs, chasseurs légers & motos
    (re.compile(r"\b(gladius|arrow|blade|glaive|hawk|avenger|titan|stalker|warlock|mustang|m50|85x|p52|p72|merlin|archimedes|nox|dragonfly|pulse|hoverquad|scout|talon)\b", re.I), 10),
    # 30s : Vaisseaux moyens / petits multi-crew (défaut général)
    (re.compile(r"\b(cutlass|constellation|connie|taurus|andromeda|aquila|phoenix|freelancer|vanguard|warden|sentinel|harbinger|hoplite|scorpius|vulture|prospector|nomad|cutter|defender|aurora|reliant|prowler|zeus|asgard|fortune)\b", re.I), 30),
]


def _load_ship_db():
    global _SHIP_DESTRUCT_DB, _DB_LOADED
    if _DB_LOADED:
        return
    csv_path = Path(__file__).resolve().parent.parent / "game_data" / "ships_loadout_flat.csv"
    if csv_path.exists():
        try:
            with open(csv_path, "r", encoding="utf-8") as f:
                for line in f:
                    parts = line.strip().split(";")
                    if len(parts) >= 4 and "selfdestruct" in parts[3].lower():
                        ship_key = parts[0].lower()
                        m = re.search(r"(\d+)s", parts[3])
                        if m:
                            _SHIP_DESTRUCT_DB[ship_key] = int(m.group(1))
        except Exception as e:
            _log.warning(f"Impossible de charger ships_loadout_flat.csv: {e}")
    _DB_LOADED = True


def resolve_default_seconds(ship_or_profile: str) -> int:
    """
    Détermine la durée officielle par défaut (en secondes) d'autodestruction
    pour un vaisseau ou un nom de profil Star Citizen.
    """
    _load_ship_db()
    if not ship_or_profile:
        return 30

    q = ship_or_profile.lower().replace("-", " ").replace("_", " ").strip()

    # 1. Correspondance exacte ou partielle dans la base de données SC
    q_slug = q.replace(" ", "_")
    for k, v in _SHIP_DESTRUCT_DB.items():
        if q_slug == k or q_slug in k:
            return v

    # 2. Recherche par jetons significatifs dans le CSV
    stop_words = {"ex", "mk1", "mk2", "mki", "mkii", "edition", "series", "ship", "vaisseau"}
    tokens = [t for t in q.split() if t not in stop_words and len(t) >= 3]
    for t in sorted(tokens, key=len, reverse=True):
        for k, v in _SHIP_DESTRUCT_DB.items():
            k_tokens = k.split("_")
            if t in k_tokens:
                return v

    # 3. Fallbacks par expressions régulières
    for pat, dur in _FAMILY_DEFAULTS:
        if pat.search(q):
            return dur

    return 30


def _custom_durations() -> dict:
    """{nom de vaisseau: secondes} choisies par le joueur (config.json)."""
    from core import config
    raw = config.load().get("self_destruct_ships") or {}
    return {k: int(v) for k, v in raw.items() if isinstance(v, (int, float)) and v > 0}


def get_ship_seconds(ship_name: str) -> int:
    """Durée choisie pour ce vaisseau, sinon la valeur officielle connue."""
    low = (ship_name or "").lower()
    for name, seconds in _custom_durations().items():
        if name.lower() == low:
            return seconds
    return resolve_default_seconds(ship_name)


def list_durations() -> dict:
    return _custom_durations()


def set_duration(ship_name: str, seconds: Optional[int]) -> bool:
    """Définit la durée d'un vaisseau ; None ou 0 supprime le réglage."""
    from core import config
    ship_name = (ship_name or "").strip()
    if not ship_name:
        return False
    cfg = config.load()
    ships = dict(cfg.get("self_destruct_ships") or {})
    if seconds is None or seconds <= 0:
        ships.pop(ship_name, None)
    else:
        ships[ship_name] = int(seconds)
    cfg["self_destruct_ships"] = ships
    config.save(cfg)
    _log.info(f"Autodestruction {ship_name} : {seconds}s")
    return True


def delete_duration(ship_name: str) -> bool:
    return set_duration(ship_name, None)


def current_ship_name() -> str:
    """Vaisseau actuel : télémétrie, sinon Game.log."""
    from core import gamelog_watcher, telemetry
    state = gamelog_watcher.get_player_state()
    return (telemetry.current_vehicle() or state.get("ship_display_name")
            or state.get("current_ship") or "")


# ── État temps réel du compte à rebours ───────────────────────────────────────
# RLock (pas Lock) : _notify() -> get_status() ré-acquiert ce verrou -- un Lock
# simple s'auto-interbloquerait des que _notify() est appele alors que le verrou
# est deja tenu par le meme thread (bug reel trouve en conditions reelles,
# cf. _countdown_worker ci-dessous -- interblocage garanti a CHAQUE fin NATURELLE
# de compte a rebours, geant ensuite tout le thread Qt principal des le prochain
# tick du QTimer de ui/overlay.py qui appelle get_status()). Les call sites
# sont en plus corriges pour ne plus appeler _notify() verrou tenu (defense en
# profondeur : les deux corrections sont independantes et complementaires).
_lock = threading.RLock()
_active: bool = False
_detonated: bool = False
_start_time: float = 0.0
_duration: float = 20.0
_ship_name: str = ""
_timer_thread: Optional[threading.Thread] = None
_callbacks: list[Callable[[dict], None]] = []


def register_callback(cb: Callable[[dict], None]):
    """Enregistre un callback pour notifier l'UI lors des changements d'état."""
    if cb not in _callbacks:
        _callbacks.append(cb)


def unregister_callback(cb: Callable[[dict], None]):
    if cb in _callbacks:
        _callbacks.remove(cb)


def _speak_async(text: str, source: str = "self-destruct"):
    """
    Lance une annonce vocale dans un thread dedie, sans jamais bloquer
    l'appelant. Deux raisons :
    1. voice.speak() est "async def" -- un appel nu sans await/asyncio.run()
       ne l'execute JAMAIS (cree juste un objet coroutine aussitot detruit).
       Bug reel trouve en conditions reelles : aucune annonce du compte a
       rebours (alerte initiale, jalons 10/5/3-2-1, detonation) ne jouait
       jamais, confirme par l'absence totale de ces phrases dans aria.log
       malgre un TTS fonctionnel au meme moment sur un autre chemin (ai.py).
    2. start()/cancel() peuvent etre appeles depuis la boucle asyncio de
       core/ai.py (ask()) -- un asyncio.run() direct depuis ce thread-la
       leverait "cannot be called from a running event loop". Un thread
       dedie evite le probleme quel que soit l'appelant, et garde le
       countdown_worker reactif (pas bloque plusieurs secondes par la
       synthese vocale pendant sa boucle de timing a 0.2s).
    """
    from core import voice

    def _runner():
        try:
            asyncio.run(voice.speak(text, source=source))
        except Exception as e:
            _log.warning(f"TTS self_destruct erreur: {e}")

    threading.Thread(target=_runner, daemon=True, name="SelfDestructTTS").start()


def _notify():
    status = get_status()
    for cb in list(_callbacks):
        try:
            cb(status)
        except Exception as e:
            _log.error(f"Erreur callback self_destruct: {e}")


def get_status() -> dict:
    """Retourne l'état actuel pour l'overlay PC et le pont Xeneon."""
    with _lock:
        if not _active:
            return {
                "active": False,
                "detonated": False,
                "remaining": 0.0,
                "duration": 0.0,
                "progress": 0.0,
                "ship": "",
                "profile": "",
            }
        now = time.time()
        elapsed = now - _start_time
        remaining = max(0.0, _duration - elapsed)
        progress = min(1.0, max(0.0, elapsed / _duration)) if _duration > 0 else 1.0
        return {
            "active": True,
            "detonated": _detonated,
            "remaining": round(remaining, 1),
            "duration": round(_duration, 1),
            "progress": round(progress, 3),
            "ship": _ship_name,
            "profile": "",
        }


def is_active() -> bool:
    with _lock:
        return _active


def _countdown_worker(duration: float, start_ts: float):
    """Fil d'exécution des annonces vocales intermédiaires et détonation."""
    global _active, _detonated

    last_spoken_milestone = None
    while True:
        time.sleep(0.2)
        with _lock:
            if not _active or _start_time != start_ts:
                return
            remaining = duration - (time.time() - start_ts)
            if remaining <= 0:
                break

        rem_int = int(remaining)
        # Jalons d'annonces vocales
        if rem_int == 10 and last_spoken_milestone != 10 and duration > 15:
            last_spoken_milestone = 10
            _speak_async("Attention, détonation dans 10 secondes !")
        elif rem_int == 5 and last_spoken_milestone != 5:
            last_spoken_milestone = 5
            _speak_async("5 secondes !")
        elif rem_int == 3 and last_spoken_milestone != 3:
            last_spoken_milestone = 3
            _speak_async("3, 2, 1...")

    # _notify() APPELLE get_status(), qui re-acquiert _lock -- ne JAMAIS
    # l'appeler alors que le verrou est deja tenu (bug reel corrige : avant
    # ce fix, ceci interbloquait le thread a CHAQUE fin naturelle de compte a
    # rebours, puis gelait tout le thread Qt principal des le prochain tick
    # du QTimer de ui/overlay.py qui lit get_status() -- percu comme "ARIA
    # plante", confirme sur data/aria.log : silence total pendant 34 min
    # pile a partir de l'instant de detonation prevu).
    with _lock:
        if not _active or _start_time != start_ts:
            return
        _detonated = True
    _notify()

    # Annonce vocale de détonation
    _speak_async("Détonation ! Signal télémétrique du vaisseau perdu.")

    # Sortie du vaisseau si le joueur était encore marqué à bord.
    # get_player_state() retourne une COPIE (pas de reference live) -- muter
    # le dict retourne est un no-op silencieux ; set_in_ship() est le setter
    # reel deja expose par gamelog_watcher pour cet usage.
    try:
        from core import gamelog_watcher
        pstate = gamelog_watcher.get_player_state()
        if pstate.get("in_ship"):
            gamelog_watcher.set_in_ship(False)
    except Exception:
        pass

    # Affiche l'écran de détonation pendant 4 secondes
    time.sleep(4.0)

    should_notify = False
    with _lock:
        if _start_time == start_ts:
            _active = False
            _detonated = False
            should_notify = True
    if should_notify:
        _notify()


def start(duration: Optional[float] = None, ship: Optional[str] = None) -> dict:
    """Déclenche le compte à rebours d'autodestruction."""
    global _active, _start_time, _duration, _ship_name, _timer_thread

    if ship is None:
        ship = current_ship_name()
    if duration is None:
        duration = float(get_ship_seconds(ship))

    with _lock:
        _active = True
        _start_time = time.time()
        _duration = duration
        _ship_name = ship or "Vaisseau"

    _log.warning(f"AUTODESTRUCTION ACTIVÉE : {duration}s sur {ship} ")
    _speak_async(f"Alerte, autodestruction engagée ! {int(duration)} secondes avant détonation. Évacuez immédiatement !")
    _notify()

    _timer_thread = threading.Thread(
        target=_countdown_worker,
        args=(duration, _start_time),
        daemon=True,
        name="SelfDestructCountdown"
    )
    _timer_thread.start()
    return get_status()


def cancel() -> dict:
    """Annule le compte à rebours d'autodestruction en cours."""
    global _active, _detonated

    was_active = False
    with _lock:
        if _active:
            _active = False
            _detonated = False
            was_active = True

    if was_active:
        _log.info("Autodestruction ANNULÉE.")
        _speak_async("Autodestruction annulée. Systèmes du vaisseau stabilisés.")
        _notify()

    return get_status()
