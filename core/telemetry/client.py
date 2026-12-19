"""Client gRPC en LECTURE SEULE du service de télémétrie de Star Citizen.

Seul le flux `TelemetryStream` est appelé : aucune action de jeu n'est jamais
envoyée. L'adresse est toujours la boucle locale (127.0.0.1).
"""
import logging
import os
import random
import socket
import sys
import threading
import time
from typing import Callable

import grpc

_GEN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gen")
if _GEN_DIR not in sys.path:
    sys.path.append(_GEN_DIR)

from sc.game.telemetry.v1 import api_pb2, api_pb2_grpc  # noqa: E402

_log = logging.getLogger("aria.telemetry")

HOST = "127.0.0.1"
DEFAULT_PORT = 2942
_MAX_MESSAGE = 1024 * 1024
_BACKOFF_MIN_S = 1.0
_BACKOFF_MAX_S = 30.0
_CONNECT_TIMEOUT_S = 2.0

# États publiés par on_status
DISABLED = "disabled"
CONNECTING = "connecting"
UNREACHABLE = "unreachable"   # jeu fermé ou télémétrie désactivée
WAITING = "waiting"           # connecté, aucune trame (menu, chargement)
CONNECTED = "connected"
REFUSED = "refused"           # phrase de passe absente ou fausse

MESSAGES = {
    DISABLED: "Télémétrie désactivée",
    CONNECTING: "Connexion au jeu…",
    UNREACHABLE: "Jeu injoignable (fermé, ou télémétrie non activée)",
    WAITING: "Connecté, en attente de données (menu ou chargement)",
    CONNECTED: "Connecté au jeu",
    REFUSED: "Phrase de passe refusée : recopie-la depuis les options du jeu",
}


def next_backoff(current: float) -> float:
    return min(_BACKOFF_MAX_S, current * 2)


class TelemetryClient:
    """Une instance = une session. `stop()` ne bloque pas ; pour redémarrer,
    créer une nouvelle instance (aucun ancien thread ne peut ressusciter)."""

    def __init__(self, port: int, passphrase: str,
                 on_frame: Callable, on_status: Callable[[str], None]):
        self._port = int(port)
        self._passphrase = (passphrase or "").strip()
        self._on_frame = on_frame
        self._on_status = on_status
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._call = None
        self._status = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="telemetry")

    @property
    def status(self) -> str:
        return self._status or CONNECTING

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            call = self._call
        if call is not None:
            call.cancel()  # débloque la lecture ; le thread ferme son canal

    def _set_status(self, status: str) -> None:
        if status == self._status or self._stop.is_set():
            return
        self._status = status
        _log.info("Telemetrie : %s", status)
        try:
            self._on_status(status)
        except Exception:
            _log.exception("Telemetrie : callback d'etat en erreur")

    def _metadata(self) -> list:
        if not self._passphrase:
            return []
        return [("authorization", "Bearer " + self._passphrase)]

    def _port_open(self) -> bool:
        """Un simple essai TCP : évite de surveiller la connexion via gRPC."""
        try:
            with socket.create_connection((HOST, self._port), timeout=_CONNECT_TIMEOUT_S):
                return True
        except OSError:
            return False

    def _run(self) -> None:
        delay = _BACKOFF_MIN_S
        self._set_status(CONNECTING)
        while not self._stop.is_set():
            got_frame = False
            channel = None
            try:
                if not self._port_open():
                    self._set_status(UNREACHABLE)
                else:
                    channel = grpc.insecure_channel(f"{HOST}:{self._port}", options=[
                        ("grpc.max_receive_message_length", _MAX_MESSAGE),
                        ("grpc.enable_http_proxy", 0),
                    ])
                    stub = api_pb2_grpc.GameTelemetryServiceStub(channel)
                    call = stub.TelemetryStream(api_pb2.TelemetryStreamRequest(),
                                                metadata=self._metadata())
                    with self._lock:
                        self._call = call
                    if self._stop.is_set():
                        call.cancel()
                    # Au menu principal le jeu peut ne rien envoyer : ce n'est
                    # pas une déconnexion. Un refus arrive aussitôt.
                    self._set_status(WAITING)
                    for frame in call:
                        if self._stop.is_set():
                            break
                        got_frame = True
                        self._set_status(CONNECTED)
                        try:
                            self._on_frame(frame)
                        except Exception:
                            _log.exception("Telemetrie : trame non traitee")
                    self._set_status(UNREACHABLE)
            except grpc.RpcError as e:
                code = e.code()
                if code == grpc.StatusCode.UNAUTHENTICATED:
                    # Terminal : insister ne ferait que déclencher la limite
                    # d'essais du jeu. Un nouveau réglage recrée le client.
                    self._set_status(REFUSED)
                    break
                if code != grpc.StatusCode.CANCELLED:
                    _log.debug("Telemetrie : erreur gRPC %s", code)
                    self._set_status(UNREACHABLE)
            finally:
                with self._lock:
                    self._call = None
                if channel is not None:
                    channel.close()
            if got_frame:
                delay = _BACKOFF_MIN_S
            if self._stop.wait(delay * random.uniform(0.8, 1.2)):
                break
            delay = next_backoff(delay)
