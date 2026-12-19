"""
API des Parametres pour l'ecran Xeneon Edge (widget iCUE) -- session AS.

Servie par core/xeneon_bridge.py sous /settings* (jeton obligatoire). Appelee
depuis le thread HTTP du pont : aucune fonction ici ne touche a Qt. Ce qui
doit s'executer sur le thread Qt (appliquer les reglages aux services, panneau
telemetrie) passe par des callbacks fournis par ui/overlay.py, qui emettent des
signaux Qt.

La phrase de passe de la telemetrie ne sort jamais d'ici : ni en lecture
(seul « passphrase_set » est donne) ni en ecriture.

Les regles (cles editables, validation) sont celles de core/settings_model.py,
partagees avec la fenetre Parametres du PC. Les tests voix / micro / StarHead
sont des fonctions module (run_*_test) ; celle de la telemetrie sert aussi a
cette fenetre.

Routes :
  GET  /settings                 valeurs + erreurs + infos d'affichage
  POST /settings                 {"values": {...}} -> valide, enregistre, applique
  POST /settings/validate        {"values": {...}} -> erreurs / avertissements
  GET  /settings/cost            couts Claude + Groq
  GET  /settings/notice          contenu de la page Notice
  GET  /settings/capture         etat de la detection de touche / bouton
  POST /settings/action/<nom>    tests, panneau telemetrie, detection…
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from core import config, settings_model, telemetry

_log = logging.getLogger("settings_api")

CAPTURE_TIMEOUT_S = 10.0

SOURCE_LABELS = {
    "chat":          "Chat (voix et écrit)",
    "screen_parser": "Captures d'écran (prix)",
    # Historique de la v1 (lecture d'ecran), encore present dans usage.json
    "hud_vision":    "Vision HUD (v1)",
    "multi_alert":   "Alerte tactique (v1)",
    "learning":      "Apprentissage HUD (v1)",
}
TTS_LABELS = {
    "auto":   "Auto — Edge en jeu, Kokoro sinon",
    "kokoro": "Kokoro — local, haute qualité",
    "edge":   "Edge-TTS — Microsoft, rapide",
    "piper":  "Piper — local, léger",
}


# ── Tests partages avec la fenetre PC ─────────────────────────────────────────
def run_tts_test(engine: str) -> str:
    """Lit une phrase avec `engine`, retablit ensuite le moteur enregistre."""
    from core import voice
    saved = config.load().get("tts_engine", "kokoro")
    try:
        if voice.is_muted():
            return "Voix coupée (bouton muet d'ARIA)."
        voice.set_tts_engine(engine)
        asyncio.run(voice.speak("Test de la voix d'ARIA. Tous les systèmes sont nominaux.",
                                source="test-parametres"))
        return f"✓ Moteur réellement utilisé : {voice._last_tts_used}"
    except Exception as e:
        return f"Erreur : {type(e).__name__}: {e}"
    finally:
        voice.set_tts_engine(saved)


def run_mic_test(seconds: float = 3.0) -> str:
    """Enregistre `seconds` s, puis durée, niveau et transcription Groq."""
    from core import voice
    try:
        stop = threading.Event()
        threading.Timer(seconds, stop.set).start()
        audio = voice.record_audio(stop)
        if audio.size == 0:
            return "Aucun son capté."
        dur = len(audio) / 16000
        peak = float(abs(audio).max())
        level = "très faible — micro muet ?" if peak < 0.02 else ("correct" if peak < 0.9 else "saturé")
        text = voice.transcribe(audio)
        return f"{dur:.1f} s · niveau {peak:.2f} ({level})\n« {text or '(rien / filtré)'} »"
    except Exception as e:
        return f"Erreur : {type(e).__name__}: {e}"


def run_starhead_test() -> str:
    from core import starhead
    t0 = time.perf_counter()
    text = asyncio.run(starhead.call_tool("sc_ship_info", {"ship": "Carrack"}))
    if text.startswith("StarHead indisponible"):
        return f"✕ {text.split('.')[0]}."
    return f"✓ Réponse en {time.perf_counter() - t0:.1f} s."


def run_telemetry_test(port: int, passphrase: str) -> tuple[bool, str]:
    """Essai de connexion (bloquant, jusqu'a ~8 s). Le texte d'une exception
    n'est pas repris : il pourrait contenir la phrase de passe."""
    try:
        return telemetry.test_connection(port, passphrase)
    except Exception as e:
        return False, f"Erreur : {type(e).__name__}"


# ── API ───────────────────────────────────────────────────────────────────────
class SettingsApi:
    def __init__(self,
                 apply_settings: Callable[[dict], None],
                 pc_dialog_open: Callable[[], bool] = lambda: False,
                 set_telemetry_panel: Callable[[bool], None] = lambda on: None,
                 telemetry_panel_visible: Callable[[], bool] = lambda: False):
        self._apply = apply_settings
        self._pc_dialog_open = pc_dialog_open
        self._set_telemetry_panel = set_telemetry_panel
        self._telemetry_panel_visible = telemetry_panel_visible
        self._capture = {"state": "idle", "target": None, "value": None, "started": 0.0}
        self._capture_lock = threading.Lock()

    # Point d'entree du pont
    def handle(self, method: str, path: str, query: dict, body: Optional[dict]) -> tuple[int, dict]:
        route = path[len("/settings"):] or "/"
        if method == "GET":
            if route in ("/", ""):
                return 200, self.get_settings()
            if route == "/cost":
                return 200, self.get_cost()
            if route == "/notice":
                return 200, self.get_notice()
            if route == "/capture":
                return 200, self.capture_status()
        elif method == "POST":
            values = (body or {}).get("values") if isinstance(body, dict) else None
            if route in ("/", ""):
                return self.save(values)
            if route == "/validate":
                return 200, self.validate(values)
            if route.startswith("/action/"):
                return self.action(route[len("/action/"):], body or {})
        return 404, {"error": "not found"}

    # -- Lecture ---------------------------------------------------------------
    def get_settings(self) -> dict:
        cfg = config.load()
        values = settings_model.current_values(cfg)
        return {"values": values, **self._checks(values), "meta": self._meta(cfg)}

    def _checks(self, values: dict) -> dict:
        return {
            "problems": settings_model.problems(values),
            "warnings": settings_model.warnings(values),
            "paths": {
                "screenshot_folder": Path(values.get("screenshot_folder") or "").is_dir()
                if values.get("screenshot_folder") else False,
                "gamelog_path": Path(values.get("gamelog_path") or "").is_file()
                if values.get("gamelog_path") else False,
            },
        }

    def _meta(self, cfg: dict) -> dict:
        from core import hotkey, starhead, xeneon_bridge
        from core import profile as pilot_profile
        from core.sc_bindings import load_bindings, load_keywords

        joys = []
        try:
            for label in hotkey.list_joysticks():
                idx, _, name = label.partition(":")
                joys.append({"index": int(idx), "name": name.strip()})
        except Exception as e:
            _log.debug(f"joysticks: {e}")

        status = telemetry.get_status()
        p = pilot_profile.load()
        return {
            "joysticks": joys,
            "tts_engines": [{"id": k, "label": v} for k, v in TTS_LABELS.items()],
            "starhead_catalog": [
                {k: t.get(k) for k in ("name", "group", "title", "desc", "note", "default")}
                for t in starhead.CATALOG
            ],
            "telemetry": {
                "state": status["state"], "message": status["message"],
                "passphrase_set": bool((cfg.get("telemetry_passphrase") or "").strip()),
                "panel_visible": bool(self._telemetry_panel_visible()),
            },
            "bindings": {"actions": len(load_bindings()), "keywords": len(load_keywords())},
            "profile": {"main_ship": p.get("main_ship") or "", "home_base": p.get("home_base") or "",
                        "notes": len(p.get("notes", []))},
            "xeneon": {"running": xeneon_bridge.is_running(), "port": xeneon_bridge.current_port()},
            "api_keys": {"ANTHROPIC_API_KEY": bool(os.environ.get("ANTHROPIC_API_KEY")),
                         "GROQ_API_KEY": bool(os.environ.get("GROQ_API_KEY"))},
            "data_dir": str(config.data_dir()),
            "hotkeys_running": hotkey.is_running(),
            "pc_dialog_open": bool(self._pc_dialog_open()),
        }

    def get_cost(self) -> dict:
        from core import usage
        stats = usage.get_stats()
        sources = sorted(stats.get("sources", {}).items(),
                         key=lambda kv: kv[1].get("cost_usd", 0), reverse=True)
        return {
            "claude_usd": stats["cost_usd"],
            "total_usd": stats.get("total_usd", stats["cost_usd"]),
            "since": stats.get("since"),
            "sources": [{"id": k, "label": SOURCE_LABELS.get(k, k), **v} for k, v in sources],
            "groq": stats.get("groq") or {},
            "claude_prices": {m: list(p) for m, p in usage.prices().items()},
            "groq_prices": usage.groq_prices(),
            "groq_min_billed_s": usage.GROQ_MIN_BILLED_S,
        }

    def get_notice(self) -> dict:
        from ui.notice_content import SECTIONS
        return {"sections": [{"anchor": a, "title": t, "intro": i,
                              "entries": [{"title": n, "text": x} for n, x in e]}
                             for a, t, i, e in SECTIONS]}

    # -- Ecriture --------------------------------------------------------------
    def _merged(self, values) -> tuple[dict, list[str]]:
        current = settings_model.current_values(config.load())
        clean, errors = settings_model.sanitize(values if isinstance(values, dict) else {})
        current.update(clean)
        return current, errors

    def validate(self, values) -> dict:
        merged, errors = self._merged(values)
        checks = self._checks(merged)
        checks["problems"] = errors + checks["problems"]
        return checks

    def save(self, values) -> tuple[int, dict]:
        if self._pc_dialog_open():
            return 409, {"ok": False, "problems": [
                "Les Paramètres sont ouverts sur le PC : ferme-les avant de modifier depuis l'écran."]}
        merged, errors = self._merged(values)
        probs = errors + settings_model.problems(merged)
        if probs:
            return 400, {"ok": False, "problems": probs}
        cfg = settings_model.merge_into_config(config.load(), merged)
        config.save(cfg)
        _log.info("Réglages enregistrés depuis l'écran Xeneon")
        self._apply(cfg)
        return 200, {"ok": True, "values": settings_model.current_values(cfg)}

    # -- Actions ---------------------------------------------------------------
    def action(self, name: str, body: dict) -> tuple[int, dict]:
        from core import usage
        if name == "test_tts":
            engine = body.get("engine")
            if engine not in settings_model.TTS_ENGINES:
                return 400, {"ok": False, "error": "moteur inconnu"}
            return 200, {"ok": True, "message": run_tts_test(engine)}
        if name == "test_mic":
            return 200, {"ok": True, "message": run_mic_test()}
        if name == "test_starhead":
            return 200, {"ok": True, "message": run_starhead_test()}
        if name == "test_telemetry":
            # Port et phrase ENREGISTRES : rien n'est repris de la requete
            cfg = config.load()
            ok, message = run_telemetry_test(settings_model.current_values(cfg)["telemetry_port"],
                                             cfg.get("telemetry_passphrase", ""))
            return 200, {"ok": ok, "message": message}
        if name == "telemetry_panel":
            if not isinstance(body.get("on"), bool):
                return 400, {"ok": False, "error": "« on » doit être vrai ou faux"}
            self._set_telemetry_panel(body["on"])
            return 200, {"ok": True}
        if name == "reset_cost":
            if body.get("confirm") is not True:
                return 400, {"ok": False, "error": "confirmation requise"}
            usage.reset()
            return 200, {"ok": True}
        if name == "capture_key":
            return self._start_capture("key", body.get("target"))
        if name == "capture_button":
            return self._start_capture("button", "joystick")
        if name == "capture_cancel":
            self._cancel_capture("cancelled")
            return 200, {"ok": True}
        return 404, {"ok": False, "error": f"action inconnue : {name}"}

    # -- Detection de touche / bouton (via le listener global d'ARIA) ------------
    def _start_capture(self, kind: str, target) -> tuple[int, dict]:
        from core import hotkey
        if kind == "key" and target not in ("hotkey", "capture_hotkey"):
            return 400, {"ok": False, "error": "cible inconnue"}
        if not hotkey.is_running():
            return 409, {"ok": False, "error": "Service des raccourcis arrêté."}
        with self._capture_lock:
            hotkey.cancel_capture()
            self._capture = {"state": "waiting", "target": target, "value": None,
                             "started": time.time()}
        if kind == "key":
            hotkey.capture_next_key(lambda k: self._capture_done(target, k))
        else:
            hotkey.capture_next_button(lambda j, b: self._capture_done(target, {"joy": j, "button": b}))
        return 200, {"ok": True}

    def _capture_done(self, target, value):
        with self._capture_lock:
            if self._capture["state"] == "waiting" and self._capture["target"] == target:
                if value == "esc":
                    self._capture.update(state="cancelled", value=None)
                else:
                    self._capture.update(state="done", value=value)

    def _cancel_capture(self, state: str):
        from core import hotkey
        hotkey.cancel_capture()
        with self._capture_lock:
            if self._capture["state"] == "waiting":
                self._capture.update(state=state, value=None)

    def capture_status(self) -> dict:
        if (self._capture["state"] == "waiting"
                and time.time() - self._capture["started"] > CAPTURE_TIMEOUT_S):
            self._cancel_capture("timeout")
        c = self._capture
        return {"state": c["state"], "target": c["target"], "value": c["value"]}
