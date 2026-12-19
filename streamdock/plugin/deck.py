"""Événements StreamDock -> touches et molettes."""
import logging
import threading
import time

import catalog
import render
from dials import DIALS
from widgets import KEYS

_log = logging.getLogger("stardeck")
PREFIX = "com.ariashare.telemetry."
STATUS_TEXT = {"connected": "Connecté au jeu", "waiting": "Connecté, en attente du jeu",
               "connecting": "Connexion au jeu…", "unreachable": "Jeu fermé ou télémétrie désactivée",
               "refused": "Phrase de passe refusée : copie-la depuis les options du jeu"}
KINDS = {**KEYS, **DIALS}


class Deck:
    def __init__(self, send, game, icons, plugin_uuid="", run=None):
        self.send = send
        self.game = game
        self.icons = icons
        self.uuid = plugin_uuid
        self.widgets = {}
        self.lock = threading.RLock()
        # Les appels au jeu ne bloquent pas la lecture des événements
        self.run = run or (lambda fn: threading.Thread(target=fn, daemon=True).start())

    # --- services offerts aux touches ------------------------------------

    def frame(self):
        return self.game.frame()

    def status(self):
        return self.game.status

    def debug(self):
        return self.game.debug()

    def history(self, key, seconds):
        return self.game.history(key, seconds)

    def reset_history(self):
        self.game.reset_history()

    def reconnect(self):
        self.game.reconnect()

    def contract(self, f):
        if f is None or not f.HasField("actor") or not f.actor.state.HasField("tracked_contract"):
            return None
        return self.game.contract

    def objective_done_until(self):
        return self.game.objective_done_until

    def fire(self, widget, name, hold_ms=0):
        """Appelé UNIQUEMENT depuis un geste du joueur."""
        if not name:
            return
        context = next((c for c, w in self.widgets.items() if w is widget), None)

        def go():
            try:
                error = self.game.trigger(name, int(float(hold_ms or 0)))
            except Exception:
                _log.exception("Action %s en erreur", name)
                error = "ERREUR"
            if error:
                with self.lock:
                    widget.flash(error)
                self.send({"event": "showAlert", "context": context})

        self.run(go)

    # --- événements ------------------------------------------------------

    def handle(self, msg):
        with self.lock:
            self._handle(msg)

    def _create(self, context, kind, settings, on_knob=False):
        widget = KINDS[kind](settings, self)
        widget.kind = kind
        widget.on_knob = on_knob        # posé sur une molette (zone du bandeau)
        self.widgets[context] = widget
        return widget

    def _handle(self, msg):
        event, context = msg.get("event"), msg.get("context")
        payload = msg.get("payload") or {}
        if event == "didReceiveGlobalSettings":
            self.game.set_overrides(payload.get("settings"))
            return
        if event == "willAppear":
            kind = str(msg.get("action", "")).replace(PREFIX, "")
            if kind in KINDS:
                on_knob = payload.get("controller") in ("Knob", "Encoder")
                _log.info("Touche %s : controleur %s, place %s", kind,
                          payload.get("controller"), payload.get("coordinates"))
                self._create(context, kind, payload.get("settings"), on_knob)
            return
        if event == "sendToPlugin":
            context = payload.get("targetContext") or context
        widget = self.widgets.get(context)
        if widget is None:
            return
        if event == "willDisappear":
            del self.widgets[context]
        elif event == "didReceiveSettings":
            settings = payload.get("settings") or {}
            if settings != widget.settings:
                self._create(context, widget.kind, settings, widget.on_knob)
        elif event in ("keyDown", "dialDown"):
            widget.down()
        elif event in ("keyUp", "dialUp"):
            widget.up()
        elif event == "dialRotate":
            if payload.get("ticks"):
                widget.rotate(payload["ticks"])
        elif event == "touchTap":
            widget.tap()
        elif event == "propertyInspectorDidAppear":
            self.send_form(context, widget)
        elif event == "sendToPlugin":
            self._from_inspector(context, widget, payload)

    # --- réglages dans StreamDock ----------------------------------------

    def action_choices(self):
        names = sorted(self.game.actions) or sorted(
            {a[2] for a in catalog.STATES.values()} | {a[3] for a in catalog.GAUGES.values() if a[3]})
        return [[n, n] for n in names]

    def send_form(self, context, widget):
        fields = widget.fields(self.action_choices())
        # Reprise d'ARIA : ces champs ne servent que si le jeu la refuse
        if self.game.status == "refused" or any(self.game.overrides.values()):
            for name, label, kind in (("passphrase", "Phrase de passe", "password"), ("port", "Port", "number")):
                fields.append({"key": name, "label": label, "type": kind, "global": True,
                               "value": self.game.overrides.get(name, "")})
        hint = STATUS_TEXT.get(self.game.status, self.game.status)
        if self.game.actions_listed and not self.game.actions:
            hint += " — aucune action : active « Game Telemetry Actions » dans le jeu"
        self.send({"event": "sendToPropertyInspector", "context": context, "action": PREFIX + widget.kind,
                   "payload": {"fields": fields, "status": hint}})

    def _from_inspector(self, context, widget, payload):
        if payload.get("request") == "form":
            self.send_form(context, widget)
            return
        name = payload.get("key")
        if not name:
            return
        if payload.get("global"):
            values = dict(self.game.overrides, **{name: payload.get("value", "")})
            self.game.set_overrides(values)
            self.send({"event": "setGlobalSettings", "context": self.uuid, "payload": values})
            return
        settings = dict(widget.settings, **{name: payload.get("value", "")})
        widget = self._create(context, widget.kind, settings, widget.on_knob)
        self.send({"event": "setSettings", "context": context, "payload": settings})
        if name == "item":
            self.send_form(context, widget)

    # --- affichage -------------------------------------------------------

    def spec(self, widget, now):
        spec = widget.spec(self.game.frame(), now)
        if widget.on_knob and spec[0] != "dial":
            spec = "wide", spec
        confirm = widget.confirming(now)
        text, color, until = widget.note
        if confirm:
            return "badge", spec, confirm, "warn"
        if now < until:
            return "badge", spec, text, color
        if self.game.status == "refused":
            return "badge", spec, "PHRASE ?", "crit"
        return spec

    def refresh(self, now=None):
        now = now or time.time()
        with self.lock:
            for context, widget in list(self.widgets.items()):
                try:
                    spec = self.spec(widget, now)
                    if spec == widget.drawn:
                        continue
                    image = render.data_uri(render.draw(spec, self.icons))
                    self.send({"event": "setImage", "context": context,
                               "payload": {"target": 0, "image": image}})
                    widget.drawn = spec
                except Exception:
                    _log.exception("Touche %s non dessinee", widget.kind)
