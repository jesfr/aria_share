"""Liaison avec le service officiel de Star Citizen, sur 127.0.0.1.

`trigger()` est la SEULE fonction qui envoie quelque chose au jeu, et seul un
geste physique sur une touche ou une molette l'appelle (licence du SDK, §4).
"""
import json
import logging
import threading
import time
from collections import deque

import grpc

try:
    from sdk import client as tc          # plugin installé
except ImportError:
    from core.telemetry import client as tc   # dépôt (tests)

from sc.game.telemetry.v1 import api_pb2, api_pb2_grpc

_log = logging.getLogger("stardeck")
STALE_S = 2.0


class Game:
    def __init__(self, aria_config: str = ""):
        self.aria_config = aria_config
        self.overrides = {}            # réglages saisis dans StreamDock
        self.status = tc.CONNECTING
        self.actions = {}              # nom -> peut être maintenue
        self.actions_listed = False
        self.contract = None
        self.objective_done_until = 0.0
        self._history = deque(maxlen=600)     # 5 min à 2 points par seconde
        self._debug = None
        self._client = None
        self._link = None
        self._frame = None
        self._frame_at = 0.0
        self._next_config = 0.0
        self._config = (tc.DEFAULT_PORT, "")

    # --- réglages --------------------------------------------------------

    def _read_config(self):
        port, passphrase = tc.DEFAULT_PORT, ""
        if self.aria_config:
            try:
                with open(self.aria_config, encoding="utf-8-sig") as f:
                    cfg = json.load(f)
                port = cfg.get("telemetry_port") or port
                passphrase = cfg.get("telemetry_passphrase") or ""
            except (OSError, ValueError):
                pass
        passphrase = str(self.overrides.get("passphrase") or passphrase).strip()
        try:
            port = int(self.overrides.get("port") or port)
        except (TypeError, ValueError):
            port = tc.DEFAULT_PORT
        return port, passphrase

    def set_overrides(self, values: dict) -> None:
        self.overrides = dict(values or {})
        self._next_config = 0.0

    # --- connexion -------------------------------------------------------

    def tick(self, now: float) -> None:
        """À appeler régulièrement : (re)connecte si les réglages ont changé."""
        if now >= self._next_config:
            self._next_config = now + 3.0
            self._config = self._read_config()
        if self._config != self._link:
            self.close()
            self._link = self._config
            self.status = tc.CONNECTING
            self._client = tc.TelemetryClient(*self._config, self._on_frame, self._on_status)
            self._client.start()

    def reconnect(self) -> None:
        self._link = None
        self._next_config = 0.0

    def close(self) -> None:
        if self._client:
            self._client.stop()
            self._client = None
        self._link = None
        self._frame = None

    # --- réception -------------------------------------------------------

    def _on_frame(self, frame) -> None:
        now = time.time()
        if frame.HasField("actor") and frame.actor.HasField("state") \
                and frame.actor.state.HasField("tracked_contract") \
                and frame.actor.state.tracked_contract.HasField("details"):
            self._on_contract(frame.actor.state.tracked_contract.details, now)
        if not frame.game.HasField("debug"):
            self._debug = None
        elif not self._history or now - self._history[-1][0] >= 0.5:
            self._debug = self._read_debug(frame.game.debug)
            self._history.append((now, self._debug))
        self._frame, self._frame_at = frame, now

    def _on_contract(self, d, now) -> None:
        old = self.contract
        if old and old["id"] == d.contract_id and d.objectives_completed > old["done"]:
            self.objective_done_until = now + 4
        self.contract = {
            "id": d.contract_id, "title": d.title, "done": d.objectives_completed,
            "total": d.objectives_total,
            "objective": d.current_objective.text if d.HasField("current_objective") else "",
            "ends_at": d.ends_at_unix_ms / 1000 if d.HasField("ends_at_unix_ms") else None,
        }

    @staticmethod
    def _read_debug(d) -> dict:
        net = d.network if d.HasField("network") else None
        return {"fps": d.fps, "frame_ms": d.frame_time_ms, "main_ms": d.main_thread_ms,
                "render_ms": d.render_thread_ms, "gpu_ms": d.gpu_ms if d.HasField("gpu_ms") else None,
                "vram": (d.vram.used_mb, d.vram.budget_mb) if d.HasField("vram") else None,
                "ping": net.ping_ms if net else None, "loss": net.packet_loss_percent if net else None,
                "server_fps": d.server.fps if d.HasField("server") else None}

    def _on_status(self, status: str) -> None:
        self.status = status
        if status != tc.CONNECTED:
            self._frame = None
        if status in (tc.WAITING, tc.CONNECTED) and not self.actions_listed:
            self.actions_listed = True
            threading.Thread(target=self.list_actions, daemon=True).start()
        elif status in (tc.UNREACHABLE, tc.REFUSED):
            self.actions_listed = False

    def frame(self):
        """Dernière trame, ou None si périmée."""
        return self._frame if time.time() - self._frame_at <= STALE_S else None

    def debug(self):
        return self._debug

    def history(self, key: str, seconds: float) -> tuple:
        since = time.time() - seconds
        return tuple(round(v[key]) for t, v in list(self._history) if t >= since and v[key] is not None)

    def reset_history(self) -> None:
        self._history.clear()

    # --- actions ---------------------------------------------------------

    def _call(self, method, request):
        port, passphrase = self._config
        with grpc.insecure_channel(f"{tc.HOST}:{port}", options=[("grpc.enable_http_proxy", 0)]) as ch:
            stub = api_pb2_grpc.GameTelemetryServiceStub(ch)
            return getattr(stub, method)(request, timeout=2.0,
                                         metadata=[("authorization", "Bearer " + passphrase)])

    def list_actions(self) -> None:
        try:
            reply = self._call("ListTriggerableActions", api_pb2.ListTriggerableActionsRequest())
            self.actions = {a.action_name: a.holdable for a in reply.actions}
        except grpc.RpcError as e:
            _log.info("Liste des actions indisponible : %s", e.code())
            self.actions_listed = False

    def trigger(self, name: str, hold_ms: int = 0) -> str:
        """Retourne "" si le jeu a accepté, sinon une courte explication."""
        request = api_pb2.TriggerGameActionRequest(action_name=name)
        if hold_ms and self.actions.get(name):
            request.hold_ms = min(int(hold_ms), 10000)
        try:
            reply = self._call("TriggerGameAction", request)
        except grpc.RpcError as e:
            code = e.code()
            _log.info("Action %s : %s", name, code)
            if code == grpc.StatusCode.UNAVAILABLE:
                return "JEU FERMÉ"
            if code == grpc.StatusCode.UNAUTHENTICATED:
                return "PHRASE ?"
            return "ACTIONS NON ACTIVÉES"
        if reply.status == 1:
            return ""
        label = api_pb2.TriggerGameActionStatus.Name(reply.status).rsplit("STATUS_", 1)[-1]
        _log.info("Action %s refusee : %s", name, label)
        return {"UNKNOWN_ACTION": "ACTION INCONNUE", "FILTERED": "BLOQUÉ PAR LE JEU",
                "RATE_LIMITED": "TROP VITE"}.get(label, "REFUSÉ")
