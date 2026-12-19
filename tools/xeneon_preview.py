"""
Previsualisation du widget Xeneon Edge dans un navigateur, sans iCUE.

Lance le VRAI pont (core/xeneon_bridge.py) et la VRAIE API des Parametres
(core/settings_api.py), et sert en plus les fichiers du widget sous /w/ -- la
page et l'API partagent ainsi la meme origine (le widget detecte ce cas, cf.
isDevPreview() dans index.html).

/status est FICTIF (aucun jeu requis) : on choisit un scenario avec --scenario
ou, pendant que ca tourne, en ouvrant /w/scenario/<nom> (/w/scenario liste les
noms). Le widget se met a jour au sondage suivant.

Rien de reel n'est touche : les reglages sont lus et ecrits dans une COPIE
temporaire de config.json (sans la phrase de passe ni le jeton), et les actions
qui agissent sur la machine (micro, voix, reseau, detection de touche, remise a
zero du cout) sont simulees.

    python tools/xeneon_preview.py [--port 8799] [--scenario alerte4]
    puis ouvrir http://127.0.0.1:8799/w/index.html?token=preview
    (taille L du Xeneon : 1688 x 696)
"""
import argparse
import json
import mimetypes
import sys
import tempfile
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core import config, settings_model  # noqa: E402
import core.xeneon_bridge as xb  # noqa: E402
from core.settings_api import SettingsApi  # noqa: E402
from core.telemetry import client as telemetry_client  # noqa: E402

WIDGET = ROOT / "xeneon_widget"
TOKEN = "preview"


# ── Scenarios de /status ─────────────────────────────────────────────────────
def _zones(**values):
    return [{"name": k.replace("_", " "), "value": v} for k, v in values.items()]


def _four_faces(av="100%", ar="100%", ga="100%", dr="100%"):
    return _zones(Bouclier_avant=av, Bouclier_arrière=ar, Bouclier_gauche=ga, Bouclier_droit=dr)


def _ship_rest(hull="96%", h2="82%", qt="64%", decoy="24", noise="5", speed="212 m/s", alt="12.4 km",
               ground="850 m"):
    out = _zones(Coque=hull, H2_Fuel=h2, Quantum_Fuel=qt, Decoy=decoy, Noise=noise, Vitesse=speed,
                 Altitude=alt)
    return out + (_zones(Altitude_sol=ground) if ground else [])


def _pilot(health="100%", oxygen="100%", position="Stanton / Crusader / Port Olisar", contract=None):
    values = {"Santé": health, "Oxygène": oxygen, "Position": position}
    if contract:
        values["Contrat"] = contract
    return _zones(**values)


def _scene(mode, zones, ship="Anvil F8C Lightning", alerts=None, phrase=None, state="connected"):
    return {"flight_mode": mode, "hud_zones": zones, "ship": ship, "active_alert_zones": alerts or {},
            "phrase": phrase, "state": state}


def _down(state):
    return _scene("inconnu", [], state=state)


_ROUTE = _zones(Destination="Port Tressler (microTech)", Arrivée="95 s")

SCENARIOS = {
    "nominal4": _scene("scm", _four_faces() + _ship_rest() + _pilot()),
    "alerte4": _scene(
        "scm",
        _four_faces(av="12%", dr="44%") + _ship_rest(hull="31%", h2="21%", decoy="3", noise="0") + _pilot(health="72%"),
        alerts={"Bouclier avant": "critical", "Bouclier droit": "warning", "Coque": "critical",
                "H2 Fuel": "warning", "Decoy": "warning", "Noise": "critical"},
        phrase=("Bouclier avant critique !", "Bouclier avant", "critical")),
    "deux_faces": _scene(
        "nav",
        _zones(Bouclier_avant="80%", Bouclier_arrière="38%") + _ship_rest(speed="1180 m/s") + _ROUTE + _pilot(),
        ship="Aurora MR", alerts={"Bouclier arrière": "warning"}),
    "bulle": _scene(
        "quantum",
        _zones(Boucliers="100%") + _ship_rest(speed="284000 m/s", qt="17%", alt="ESPACE", ground="") + _ROUTE
        + _pilot(contract="Livraison urgente de fournitures médicales vers l'avant-poste Shubin SMO-18"),
        ship="Drake Cutter", alerts={"Quantum Fuel": "warning"}),
    "missile": _scene(
        "scm", _four_faces(av="64%") + _ship_rest() + _pilot(),
        alerts={"Missile": "critical"}, phrase=("Alerte missile !", "Missile", "critical")),
    "a_pied": _scene(
        "sol",
        _pilot(health="46%", oxygen="18%", position="Stanton / microTech / New Babbage / Hangar 12",
               contract="Nettoyer le bunker abandonné au sud de New Babbage"),
        ship="", alerts={"Santé": "critical", "Oxygène": "critical"},
        phrase=("Oxygène faible !", "Oxygène", "critical")),
    "menu": _scene("inconnu", [], ship=""),
    "autodestruction": _scene("scm", _four_faces() + _ship_rest()),
    "disabled": _down("disabled"),
    "connecting": _down("connecting"),
    "unreachable": _down("unreachable"),
    "waiting": _down("waiting"),
    "refused": _down("refused"),
}

_current = {"name": "nominal4", "muted": False, "overlay": True, "panel": False, "since": time.time()}


def _set_scenario(name):
    _current.update(name=name, since=time.time())


def _status():
    name = _current["name"]
    s = SCENARIOS[name]
    alert = None
    if s["phrase"]:
        phrase, zone, gravite = s["phrase"]
        alert = {"phrase": phrase, "zone": zone, "gravite": gravite, "ts": _current["since"]}
    sd = None
    if name == "autodestruction":
        remaining = max(0.0, 20.0 - (time.time() - _current["since"]))
        sd = {"active": True, "remaining": remaining, "duration": 20.0, "detonated": remaining <= 0,
              "ship": s["ship"]}
    return {
        "aria": {"listening": False, "speaking": False, "muted": _current["muted"],
                 "overlay_visible": _current["overlay"], "last_response": "Prévisualisation : " + name},
        "self_destruct": sd,
        "flight_mode": s["flight_mode"],
        "in_ship": bool(s["ship"]), "in_quantum": s["flight_mode"] == "quantum", "ship": s["ship"],
        "hud_zones": s["hud_zones"],
        "last_alert": alert,
        "active_alert_zones": s["active_alert_zones"],
        "telemetry": {"state": s["state"], "message": telemetry_client.MESSAGES[s["state"]]},
    }


def _action(action):
    if action == "toggle_mute":
        _current["muted"] = not _current["muted"]
    elif action == "toggle_overlay":
        _current["overlay"] = not _current["overlay"]
    elif action == "cancel_self_destruct":
        _set_scenario("nominal4")
    print(f"[preview] action {action}")
    return {"ok": True}


# ── Parametres : vraie API, actions sur la machine simulees ──────────────────
def _make_api_handler(api):
    def handle(method, path, query, body):
        route = path[len("/settings"):]
        if route == "/capture":
            return 200, {"state": "cancelled", "target": None, "value": None}
        if route.startswith("/action/"):
            name = route[len("/action/"):]
            print(f"[preview] action Paramètres simulée : {name} {body or ''}")
            if name == "telemetry_panel":
                _current["panel"] = bool((body or {}).get("on"))
            if name.startswith("capture_"):
                return 409, {"ok": False, "error": "Détection de touche indisponible en prévisualisation."}
            return 200, {"ok": True, "message": "Simulé (prévisualisation)."}
        status, payload = api.handle(method, path, query, body)
        if method == "GET" and route in ("", "/") and status == 200:
            tele = _status()["telemetry"]
            payload["meta"]["telemetry"].update(tele, panel_visible=_current["panel"])
        return status, payload
    return handle


class PreviewHandler(xb._Handler):
    def do_GET(self):
        if self.path.startswith("/w/scenario"):
            name = self.path[len("/w/scenario"):].strip("/").split("?", 1)[0]
            if name in SCENARIOS:
                _set_scenario(name)
            self._send_json({"scenario": _current["name"], "available": list(SCENARIOS)})
            return
        if self.path.startswith("/w/"):
            rel = self.path[3:].split("?", 1)[0] or "index.html"
            f = (WIDGET / rel).resolve()
            if WIDGET not in f.parents or not f.is_file():
                self.send_error(404)
                return
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


def _isolated_config() -> Path:
    """Copie de config.json sans secrets ; les ecritures vont dans la copie."""
    tmp = Path(tempfile.mkdtemp(prefix="aria_preview_")) / "config.json"
    cfg = {}
    if config.CONFIG_FILE.exists():
        cfg = json.loads(config.CONFIG_FILE.read_text(encoding="utf-8"))
    for key in (*settings_model.SECRET_KEYS, "xeneon_bridge_token"):
        cfg.pop(key, None)
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return tmp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8799)
    ap.add_argument("--scenario", choices=list(SCENARIOS), default="nominal4")
    args = ap.parse_args()

    config.CONFIG_FILE = _isolated_config()
    _set_scenario(args.scenario)

    api = SettingsApi(apply_settings=lambda cfg: print("[preview] réglages appliqués (simulé)"))
    xb._state_provider = _status
    xb._action_handler = _action
    xb._api_handler = _make_api_handler(api)
    xb._token = TOKEN
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler)
    print(f"Prévisualisation : http://127.0.0.1:{args.port}/w/index.html?token={TOKEN}")
    print(f"Scénarios : http://127.0.0.1:{args.port}/w/scenario/<{'|'.join(SCENARIOS)}>")
    print(f"Config (copie) : {config.CONFIG_FILE}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
