"""
Pont HTTP local pour le widget iCUE du Corsair XENEON EDGE (session AP).

Lie exclusivement a 127.0.0.1 -- jamais expose sur le reseau. Le widget
(execute dans le webview iCUE, un processus separe d'ARIA) fait de simples
fetch() en lecture (etat ARIA, mode de vol, valeurs de la telemetrie)
et en ecriture (2 actions : afficher/masquer l'overlay,
couper/retablir le son) -- aucune autre plugin iCUE officielle ne permet de
lire l'etat d'une app tierce, cf. skills/icue-widget-builder/docs/plugins/.

Desactive par defaut (config.json::xeneon_bridge_enabled) -- ne demarre que
si l'utilisateur l'active depuis le menu de l'icone barre des taches
("Xeneon Edge"), coherent avec la regle "aucune requete reseau par defaut"
du checklist securite Corsair meme si ce serveur est local uniquement.

Securite (session AS) : chaque requete doit porter l'en-tete `X-ARIA-Token`
egal au jeton de config.json::xeneon_bridge_token (genere par ARIA, recopie
une fois dans la propriete « bridgeToken » du widget dans iCUE). Avant, le pont
repondait `Access-Control-Allow-Origin: *` sans authentification : n'importe
quelle page web ouverte dans un navigateur pouvait lire l'etat d'ARIA et les
donnees du vaisseau, et declencher les actions. Le jeton est indispensable
depuis que le pont expose aussi les Parametres (lecture ET ecriture). Un
en-tete personnalise force en plus une requete CORS de pre-verification.

Usage :
    from core import xeneon_bridge
    xeneon_bridge.start(state_provider=..., action_handler=..., token=..., api_handler=...)
    xeneon_bridge.stop()
"""
from __future__ import annotations

import hmac
import json
import logging
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional
from urllib.parse import urlparse, parse_qs

_log = logging.getLogger("xeneon_bridge")

DEFAULT_PORT = 8765

_server: Optional[ThreadingHTTPServer] = None
_thread: Optional[threading.Thread] = None
_state_provider: Optional[Callable[[], dict]] = None
_action_handler: Optional[Callable[[str], dict]] = None
_api_handler: Optional[Callable[[str, str, dict, Optional[dict]], tuple]] = None
_token: str = ""

TOKEN_HEADER = "X-ARIA-Token"
MAX_BODY = 256 * 1024
API_PREFIX = "/settings"


def new_token() -> str:
    """Jeton aleatoire pour config.json::xeneon_bridge_token."""
    return secrets.token_urlsafe(18)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        _log.debug("xeneon_bridge: " + fmt, *args)

    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        # Le widget tourne dans une origine iCUE (pas http://127.0.0.1) --
        # sans ce header, fetch() echoue en CORS depuis le webview. La
        # protection est le jeton (X-ARIA-Token), pas l'origine.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, " + TOKEN_HEADER)
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _authorized(self) -> bool:
        sent = self.headers.get(TOKEN_HEADER, "")
        if _token and sent and hmac.compare_digest(sent, _token):
            return True
        self._send_json({"error": "unauthorized",
                         "hint": "Jeton du pont absent ou incorrect : recopie-le depuis "
                                 "ARIA → Paramètres → Intégrations dans la propriété "
                                 "« Jeton » du widget iCUE."}, status=401)
        return False

    def _read_body(self) -> Optional[dict]:
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length <= 0:
            return None
        if length > MAX_BODY:
            raise ValueError("corps trop volumineux")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8")) if raw.strip() else None

    def _dispatch_api(self, method: str, parsed):
        if _api_handler is None:
            self._send_json({"error": "api indisponible"}, status=503)
            return
        try:
            body = self._read_body() if method == "POST" else None
        except (ValueError, UnicodeDecodeError) as e:
            self._send_json({"ok": False, "error": f"requête invalide : {e}"}, status=400)
            return
        try:
            status, payload = _api_handler(method, parsed.path, parse_qs(parsed.query), body)
            self._send_json(payload, status=status)
        except Exception as e:
            _log.error(f"{method} {parsed.path} erreur: {e}", exc_info=True)
            self._send_json({"ok": False, "error": str(e)}, status=500)

    def do_GET(self):
        if not self._authorized():
            return
        parsed = urlparse(self.path)
        if parsed.path.startswith(API_PREFIX):
            self._dispatch_api("GET", parsed)
            return
        if parsed.path == "/status":
            try:
                data = _state_provider() if _state_provider else {}
                self._send_json(data)
            except Exception as e:
                _log.error(f"/status erreur: {e}", exc_info=True)
                self._send_json({"error": str(e)}, status=500)
            return
        self._send_json({"error": "not found"}, status=404)

    def do_POST(self):
        if not self._authorized():
            length = int(self.headers.get("Content-Length", 0) or 0)
            if 0 < length <= MAX_BODY:
                self.rfile.read(length)
            return
        parsed = urlparse(self.path)
        if parsed.path.startswith(API_PREFIX):
            self._dispatch_api("POST", parsed)
            return
        if parsed.path.startswith("/action/"):
            action = parsed.path[len("/action/"):]
            length = int(self.headers.get("Content-Length", 0) or 0)
            if length:
                self.rfile.read(length)  # corps ignore -- actions sans parametres
            try:
                result = _action_handler(action) if _action_handler else {"ok": False, "error": "pont non initialise"}
                self._send_json(result)
            except Exception as e:
                _log.error(f"action '{action}' erreur: {e}", exc_info=True)
                self._send_json({"ok": False, "error": str(e)}, status=500)
            return
        self._send_json({"error": "not found"}, status=404)


def start(state_provider: Callable[[], dict], action_handler: Callable[[str], dict],
          port: int = DEFAULT_PORT,
          token: str = "", api_handler=None) -> int:
    """Demarre le pont (no-op si deja demarre). Retourne le port effectif.
    `token` obligatoire : sans jeton, toutes les requetes sont refusees (401).
    `api_handler(method, path, query, body) -> (status, dict)` sert /settings*."""
    global _server, _thread, _state_provider, _action_handler
    global _api_handler, _token
    if _server is not None:
        return _server.server_address[1]
    _state_provider = state_provider
    _action_handler = action_handler
    _api_handler = api_handler
    _token = token or ""
    if not _token:
        _log.warning("Pont Xeneon Edge sans jeton : toutes les requetes seront refusees")
    _server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    _thread = threading.Thread(target=_server.serve_forever, daemon=True, name="xeneon-bridge")
    _thread.start()
    bound_port = _server.server_address[1]
    _log.info(f"Pont Xeneon Edge demarre sur http://127.0.0.1:{bound_port}")
    return bound_port


def stop():
    """Arrete le pont (no-op si deja arrete). Non-bloquant pour l'appelant Qt."""
    global _server, _thread
    if _server is None:
        return
    server = _server
    _server = None
    _thread = None

    def _shutdown():
        try:
            server.shutdown()
            server.server_close()
        except Exception as e:
            _log.warning(f"arret pont Xeneon Edge: {e}")
        _log.info("Pont Xeneon Edge arrete")

    threading.Thread(target=_shutdown, daemon=True, name="xeneon-bridge-stop").start()


def set_token(token: str):
    """Change le jeton du pont en marche (Parametres -> Integrations -> Regenerer)."""
    global _token
    _token = token or ""


def is_running() -> bool:
    return _server is not None


def current_port() -> Optional[int]:
    return _server.server_address[1] if _server is not None else None
