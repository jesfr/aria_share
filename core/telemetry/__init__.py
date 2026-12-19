"""Télémétrie officielle de Star Citizen, en lecture seule.

LICENCE (SDK section 5) : tout ce qui sort de ce module doit rester sur le PC.
Aucune valeur ne doit entrer dans un prompt d'IA, un historique de
conversation, une voix en ligne ou le journal. `core/ai.py` et `core/llm.py`
n'importent jamais ce paquet (vérifié par les tests).
"""
import logging
import threading
import time
from typing import Callable

from core.telemetry import alerts as _alerts
from core.telemetry import answers as _answers
from core.telemetry import client as _client
from core.telemetry import snapshot as _snapshot

_log = logging.getLogger("aria.telemetry")

DEFAULT_PORT = _client.DEFAULT_PORT
DEFAULT_THRESHOLDS = _alerts.DEFAULTS


def thresholds_from(cfg: dict) -> dict:
    """Seuils lus dans les clés « alert_<nom> » de config.json."""
    return _alerts.settings({k: cfg["alert_" + k] for k in _alerts.DEFAULTS if "alert_" + k in cfg})
_STALE_S = 2.0          # sans trame : valeurs considérées périmées
_PUBLISH_EVERY_S = 0.25  # rafraîchissement de l'affichage (le jeu émet à 20 Hz)

_lock = threading.Lock()
_session = None          # _Session en cours


class _Session:
    def __init__(self, thresholds: dict, on_event: Callable):
        self.thresholds = thresholds
        self.on_event = on_event
        self.engine = _alerts.AlertEngine()
        self.contracts = {}
        self.snapshot = None
        self.status = _client.CONNECTING
        self.last_publish = 0.0
        self.client = None

    def current(self) -> bool:
        return _session is self

    def emit(self, event: str, data: dict) -> None:
        if not self.current():
            return
        try:
            self.on_event(event, data)
        except Exception:
            _log.exception("Telemetrie : callback en erreur")

    def on_status(self, status: str) -> None:
        self.status = status
        if status != _client.CONNECTED:
            self.snapshot = None
            self.engine.reset()
        self.emit("status", status_dict(self))

    def on_frame(self, frame) -> None:
        if not self.current():
            return
        snap = _snapshot.build(frame, self.contracts)
        self.snapshot = snap
        for alert in self.engine.evaluate(snap, self.thresholds, snap["ts"]):
            self.emit("alert", alert)
        if snap["ts"] - self.last_publish >= _PUBLISH_EVERY_S:
            self.last_publish = snap["ts"]
            self.emit("values", {"zones": hud_zones(), "flight_mode": flight_mode()})


def status_dict(session=None) -> dict:
    session = session or _session
    state = session.status if session else _client.DISABLED
    return {"state": state, "message": _client.MESSAGES[state]}


def start(cfg: dict, on_event: Callable[[str, dict], None]) -> bool:
    """Démarre selon la configuration. Retourne False si désactivée.

    on_event(event, data) est appelé depuis le thread réseau :
    "status" {state, message} | "alert" {zone, phrase, gravite} |
    "values" {zones, flight_mode}.
    """
    global _session
    stop()
    if not cfg.get("telemetry_enabled", True):
        return False
    session = _Session(thresholds_from(cfg), on_event)
    session.client = _client.TelemetryClient(
        cfg.get("telemetry_port") or DEFAULT_PORT,
        cfg.get("telemetry_passphrase", ""),
        session.on_frame, session.on_status)
    with _lock:
        _session = session
    session.client.start()
    return True


def stop() -> None:
    """Non bloquant : appelable depuis le thread Qt."""
    global _session
    with _lock:
        session, _session = _session, None
    if session and session.client:
        session.client.stop()


def set_thresholds(cfg: dict) -> None:
    """Applique de nouveaux seuils sans reconnecter."""
    if _session and _session.thresholds != thresholds_from(cfg):
        _session.thresholds = thresholds_from(cfg)
        _session.engine.reset()   # sinon chaque Enregistrer répéterait les alertes


def is_running() -> bool:
    return _session is not None


def get_status() -> dict:
    return status_dict()


def get_snapshot() -> dict | None:
    """Dernière trame, ou None si déconnecté ou périmée."""
    session = _session
    snap = session.snapshot if session else None
    if not snap or time.time() - snap["ts"] > _STALE_S:
        return None
    return snap


def flight_mode() -> str:
    return _snapshot.flight_mode(get_snapshot())


def get_active_alert_zones() -> dict:
    session = _session
    if not session or get_snapshot() is None:
        return {}
    return dict(session.engine.active)


def current_vehicle() -> str | None:
    snap = get_snapshot()
    vehicle = snap.get("vehicle") if snap else None
    return vehicle.get("name") if vehicle else None


_FACE_ZONES = {"avant": "Bouclier avant", "arrière": "Bouclier arrière",
               "gauche": "Bouclier gauche", "droit": "Bouclier droit", "bulle": "Boucliers"}


def _distance(metres) -> str:
    return f"{metres / 1000:.1f} km" if abs(metres) >= 10000 else f"{round(metres)} m"


def hud_zones() -> list[dict]:
    """Valeurs prêtes à afficher : [{"name", "value"}] (chaînes)."""
    snap = get_snapshot()
    if not snap:
        return []
    out = []

    def add(name, value, suffix="%"):
        if value is not None:
            out.append({"name": name, "value": f"{round(value)}{suffix}"})

    vehicle = snap.get("vehicle")
    if vehicle:
        shields = vehicle.get("shields")
        if shields:
            for face, value in shields["faces"].items():
                add(_FACE_ZONES[face], value)
        add("Coque", vehicle.get("hull"))
        add("H2 Fuel", vehicle.get("h2"))
        add("Quantum Fuel", vehicle.get("qt"))
        weapons = snap.get("weapons") or {}
        add("Decoy", weapons.get("decoy"), "")
        add("Noise", weapons.get("noise"), "")
        add("Vitesse", vehicle.get("speed"), " m/s")
        if vehicle.get("altitude") is not None:
            out.append({"name": "Altitude", "value": _distance(vehicle["altitude"])})
            out.append({"name": "Altitude sol", "value": _distance(vehicle["radar_altitude"])})
        elif vehicle.get("instruments"):
            out.append({"name": "Altitude", "value": "ESPACE"})
        qd = vehicle.get("qd") or {}
        if qd.get("destination"):
            out.append({"name": "Destination", "value": qd["destination"]})
        add("Arrivée", qd.get("eta_s"), " s")
    actor = snap.get("actor")
    if actor:
        add("Santé", actor.get("health"))
        add("Oxygène", actor.get("oxygen"))
        if actor.get("location"):
            out.append({"name": "Position", "value": actor["location"]})
        contract = actor.get("contract")
        if contract:
            out.append({"name": "Contrat", "value": contract["title"]})
    return out


def try_answer(text: str) -> str | None:
    """Réponse locale à une question sur le vaisseau, sinon None."""
    topic = _answers.topic_of(text)
    if topic is None:
        return None
    return _answers.answer(topic, get_snapshot())


def test_connection(port: int, passphrase: str, timeout: float = 8.0) -> tuple[bool, str]:
    """Essai ponctuel pour le bouton « Tester ». Ne retourne aucune valeur."""
    done = threading.Event()
    result = {"state": _client.UNREACHABLE}

    def on_status(state):
        result["state"] = state
        if state in (_client.CONNECTED, _client.REFUSED, _client.UNREACHABLE):
            done.set()
        elif state == _client.WAITING:
            # Laisse 1,5 s au jeu pour refuser la phrase ou envoyer une trame
            threading.Timer(1.5, done.set).start()

    probe = _client.TelemetryClient(port or DEFAULT_PORT, passphrase,
                                    lambda frame: None, on_status)
    probe.start()
    done.wait(timeout)
    probe.stop()
    ok = result["state"] in (_client.CONNECTED, _client.WAITING)
    return ok, _client.MESSAGES[result["state"]]
