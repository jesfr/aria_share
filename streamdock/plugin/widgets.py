"""Les touches : mêmes fonctions que les touches du StarDeck."""
import time

import catalog


def card(title, *parts, edge=None):
    return ("card", title, parts, edge)


def lines(*items):
    return "lines", tuple(items)


def rows(*items):
    return "rows", tuple(items)


def blink(now):
    return int(now * 2) % 2 == 0


class Widget:
    """Base commune. `spec()` décrit l'image ; seuls les gestes déclenchent."""
    name = ""
    controllers = ("Keypad",)
    items = None            # choix du réglage « Affichage »
    item_default = None
    default = ""            # action à l'appui

    def __init__(self, settings, env):
        self.settings = dict(settings or {})
        self.env = env
        self.down_at = 0.0
        self.note = ("", "crit", 0.0)     # bandeau temporaire
        self.drawn = None

    def get(self, key, fallback=""):
        value = self.settings.get(key)
        return fallback if value in (None, "") else value

    @property
    def item(self):
        chosen = self.settings.get("item")
        return chosen if self.items and chosen in self.items else self.item_default

    def flash(self, text, color="crit", seconds=2.5):
        self.note = (text, color, time.time() + seconds)

    # --- action à l'appui --------------------------------------------------

    def default_action(self):
        return self.default

    def action(self):
        chosen = self.settings.get("press", "")
        return "" if chosen == "none" else chosen or self.default_action()

    def guarded(self, name):
        return self.settings.get("confirm") == "on" or any(w in name for w in catalog.GUARDED)

    def down(self):
        self.down_at = time.time()
        name = self.action()
        if name and not self.guarded(name):
            self.env.fire(self, name, self.get("hold_ms", 0))

    def up(self):
        name = self.action()
        held = time.time() - self.down_at if self.down_at else 0
        self.down_at = 0.0
        if name and self.guarded(name) and held >= catalog.CONFIRM_S:
            self.env.fire(self, name, self.get("hold_ms", 0))

    def confirming(self, now):
        name = self.action()
        if not self.down_at or not name or not self.guarded(name):
            return ""
        return "RELÂCHEZ" if now - self.down_at >= catalog.CONFIRM_S else "MAINTENIR…"

    def rotate(self, ticks):
        pass

    def tap(self):
        pass

    # --- réglages --------------------------------------------------------

    @staticmethod
    def choice(key, label, value, options):
        return {"key": key, "label": label, "value": value, "options": options}

    def press_field(self, choices, first=None):
        first = first or f"Par défaut ({self.default_action() or 'rien'})"
        return self.choice("press", "Appui", self.settings.get("press", ""),
                           [["", first], ["none", "(rien)"]] + choices)

    def fields(self, choices):
        out = []
        if self.items:
            options = [[k, v if isinstance(v, str) else v[0]] for k, v in self.items.items()]
            out.append(self.choice("item", "Affichage", self.item, options))
        out.append(self.press_field(choices))
        return out

    def spec(self, f, now):
        raise NotImplementedError


class Trigger(Widget):
    name = "Action de jeu"
    controllers = ("Keypad", "Knob")

    def action(self):
        return self.settings.get("action", "")

    def rotate(self, ticks):
        self.env.fire(self, self.settings.get("right" if ticks > 0 else "left", ""), 0)

    def fields(self, choices):
        options = [["", "(rien)"]] + choices
        return [
            self.choice("action", "Appui", self.get("action"), options),
            self.choice("left", "Molette à gauche", self.get("left"), options),
            self.choice("right", "Molette à droite", self.get("right"), options),
            {"key": "label", "label": "Titre", "type": "text", "value": self.get("label")},
            {"key": "hold_ms", "label": "Maintien (ms)", "type": "number", "value": self.get("hold_ms")},
            self.choice("confirm", "Confirmation", self.get("confirm"),
                        [["", "Non"], ["on", "Maintenir 1,5 s"]]),
        ]

    def spec(self, f, now):
        name, label = self.action(), self.get("label")
        text = label or name.replace("v_", "").replace("_", " ") or "À RÉGLER"
        spec = ("icon", "fallback", name or "-", text)
        if label:
            spec = ("badge", spec, label, "text")
        return spec if f is not None else ("dim", spec)


class StateToggle(Widget):
    name = "Bascule d'état"
    items, item_default = catalog.STATES, "gear"

    def default_action(self):
        return catalog.STATES[self.item][2]

    def spec(self, f, now):
        label, read, _ = catalog.STATES[self.item]
        state = read(f) or "unknown"
        shown = state if state != "unknown" else "—"
        return "icon", "derived", f"{self.item}_{state}", f"{label}\n{shown}"


class Annunciator(Widget):
    name = "Voyant"
    items, item_default = catalog.ANNUNCIATORS, "shld"

    def spec(self, f, now):
        return "icon", "ann", catalog.annunciator_image(f, self.item, blink(now)), self.item.upper()


class Gauge(Widget):
    name = "Jauge"
    items, item_default = catalog.GAUGES, "shields_faces"

    def default_action(self):
        return catalog.GAUGES[self.item][3]

    def fields(self, choices):
        out = super().fields(choices)
        out.insert(1, self.choice("style", "Style", self.get("style"), [["", "Nombre"], ["arc", "Arc"]]))
        return out

    def spec(self, f, now):
        _, short, read, _ = catalog.GAUGES[self.item]
        text, pct, level = read(f)
        if self.item == "shields_faces":
            faces = tuple((n, catalog.level(v)) for n, v in catalog.shield_faces(f).items())
            return card("", ("shields", faces, text, ""))
        pct = None if pct is None else round(pct)
        style = "arc" if self.get("style") == "arc" and pct is not None else "value"
        return card("", (style, short, text, level or "off", pct), edge=level or "off")


class ShipStatus(Widget):
    name = "État du vaisseau"
    items = {"all": "Tout", "shields": "Boucliers", "hull": "Coque", "fuel": "Carburant"}
    item_default = "all"

    def spec(self, f, now):
        sh, hu, h2, qt = catalog.shields(f), catalog.hull(f), catalog.h2(f), catalog.qt(f)
        shown = {"shields": [sh], "hull": [hu], "fuel": [h2, qt]}.get(self.item, [sh, hu, h2, qt])
        levels = [level for _, _, level in shown]
        worst = "off" if catalog.vehicle(f) is None else \
            "crit" if "crit" in levels else "warn" if "warn" in levels else "ok"
        edge = "off" if worst == "crit" and not blink(now) else worst

        def row(label, value):
            text, pct, level = value
            return label, text, level or "off", None if pct is None else round(pct)

        if self.item == "shields":
            faces = tuple((n, catalog.level(v)) for n, v in catalog.shield_faces(f).items())
            return card("", ("shields", faces, sh[0], "BOUCLIERS"), edge=edge)
        if self.item == "hull":
            pct = None if hu[1] is None else round(hu[1])
            return card("", ("arc", "COQUE", hu[0], hu[2] or "off", pct), edge=edge)
        if self.item == "fuel":
            return card("CARBURANT", rows(row("H2", h2), row("QT", qt)), edge=edge)
        return card("", rows(row("BOUCL.", sh), row("COQUE", hu), row("H2", h2), row("QT", qt)), edge=edge)


class Boost(Widget):
    name = "Boost"

    def spec(self, f, now):
        i = catalog.instruments(f)
        if i is None or not i.HasField("boost"):
            return card("BOOST", lines(("—", "dim", 44)))
        b = i.boost
        output, reserve = round(b.output * 100), round(b.reserves * 100)
        if b.critical:
            phase, color, value = "CRITIQUE", "crit", reserve
        elif b.engaged and output < 98:
            phase, color, value = "MONTÉE", "warn", output
        elif b.engaged:
            phase, color, value = "ACTIF", "ok", reserve
        elif reserve < 99:
            phase, color, value = "RECHARGE", "blue", reserve
        else:
            phase, color, value = "PRÊT", "text", reserve
        return card("BOOST", ("value", phase, f"{value}%", color, value), edge=color)


class FlightInstrument(Widget):
    name = "Instrument de vol"
    items, item_default = catalog.INSTRUMENTS, "speed"
    UNITS = {"speed": "M/S", "vertical_speed": "M/S", "atmosphere": "KG/M³"}
    TITLES = {"heading": "CAP", "speed": "VITESSE", "altitude": "ALTITUDE",
              "radar_altitude": "RADAR", "vertical_speed": "VERTICALE", "atmosphere": "ATMO"}

    def fields(self, choices):
        out = super().fields(choices)
        out.insert(1, self.choice("style", "Style", self.get("style"),
                                  [["", "Chiffres"], ["picture", "Dessin (cap)"]]))
        return out

    def spec(self, f, now):
        if self.item == "heading" and self.get("style") == "picture":
            i = catalog.instruments(f)
            return card("", ("compass", None if i is None else round(i.heading)))
        text = catalog.GAUGES[self.item][2](f)[0]
        return card(self.TITLES[self.item], lines((text or "—", "text" if text else "dim", 46),
                                                  (self.UNITS.get(self.item, ""), "dim", 20)))


class MasterMode(Widget):
    name = "Mode maître"

    def fields(self, choices):
        return [self.choice("mode", "Appui", self.get("mode"),
                            [["", "Mode suivant"], ["toggle", "Basculer NAV / SCM"],
                             ["nav", "Toujours NAV"], ["scm", "Toujours SCM"]])]

    def action(self):
        mode = self.get("mode")
        if mode == "toggle":
            current = catalog.master_mode(self.env.frame())
            return "v_master_mode_set_nav" if current and current[0] == "SCM" else "v_master_mode_set_scm"
        return {"nav": "v_master_mode_set_nav", "scm": "v_master_mode_set_scm"}.get(mode, "v_master_mode_cycle")

    def spec(self, f, now):
        current = catalog.master_mode(f)
        if current is None:
            return card("MODE MAÎTRE", lines(("—", "dim", 44)))
        name, icon, changing = current
        if changing and not blink(now):
            return card("MODE MAÎTRE", lines((name, "dim", 46)), edge="warn")
        if icon:
            return "icon", "fallback", icon, name
        return card("MODE MAÎTRE", lines((name, "ok", 46)), edge="ok")


class OperatorMode(Widget):
    name = "Mode opérateur"

    def fields(self, choices):
        fixed = [[icon, f"Toujours {label}"] for label, icon in catalog.OPERATOR.values() if icon]
        return [self.choice("press", "Appui", self.settings.get("press", ""),
                            [["", "Mode suivant"], ["v_operator_mode_cycle_back", "Mode précédent"]] + fixed)]

    def default_action(self):
        return "v_operator_mode_cycle_forward"

    def spec(self, f, now):
        mode = catalog.operator_mode(f)
        if mode is None:
            return card("OPÉRATEUR", lines(("---", "dim", 44)))
        name, icon = mode
        return ("icon", "fallback", icon, name) if icon else card("OPÉRATEUR", lines((name, "text", 30)))


class QuantumDrive(Widget):
    name = "Saut quantique"
    default = "v_toggle_qdrive_engagement"

    def spec(self, f, now):
        q = catalog.quantum(f)
        if q is None:
            return card("QUANTUM", lines(("---", "dim", 44)))
        out = [(q["phase"], q["color"], 30)]
        if q["travel"] and q["eta"] is not None:
            out.append((catalog.clock(q["eta"]), "text", 36))
        elif q["progress"] is not None:
            out.append((f"{q['progress']}%", "text", 34))
        if q["destination"]:
            out.append((q["destination"], "dim", 19))
        return card("QUANTUM", lines(*out), edge=q["color"])


class Navigation(Widget):
    name = "Navigation"

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.up_levels = 0          # 0 = lieu le plus précis
        self.place = None
        self.arrived_until = 0.0

    def fields(self, choices):
        return []

    def action(self):
        return ""

    def down(self):
        self.down_at = time.time()

    def up(self):
        if self.down_at and time.time() - self.down_at >= 0.5:
            self.up_levels = 0
        else:
            self.up_levels += 1
        self.down_at = 0.0

    def spec(self, f, now):
        chain = catalog.places(f)
        if not chain:
            return card("POSITION", lines(("—", "dim", 44)))
        if chain[-1] != self.place:
            if self.place is not None:
                self.arrived_until = now + 4
                self.up_levels = 0
            self.place = chain[-1]
        index = len(chain) - 1 - self.up_levels % len(chain)
        arrived = now < self.arrived_until
        out = [(chain[index], "ok" if arrived else "text", 28)]
        if index:
            out.append((chain[index - 1], "dim", 19))
        return card("ARRIVÉE" if arrived else f"NIVEAU {index + 1}/{len(chain)}", lines(*out))


class Pilot(Widget):
    name = "Pilote"

    def fields(self, choices):
        out = super().fields(choices)
        out.insert(0, self.choice("name", "Nom", self.get("name"), [["", "Masqué"], ["on", "Affiché"]]))
        return out

    def spec(self, f, now):
        who = catalog.pilot(f)
        law = catalog.law(f)
        name = who[0] if who and self.get("name") == "on" else ""
        return card("", ("emblem", who[1] if who else None, name, bool(law and law[1])))


class Mission(Widget):
    name = "Mission"

    def spec(self, f, now):
        contract = self.env.contract(f)
        if not contract:
            return card("CONTRAT", lines(("—", "dim", 44)))
        done = now < self.env.objective_done_until()
        out = [(f"{contract['done']}/{contract['total']}", "ok" if done else "text", 42)]
        if contract.get("ends_at"):
            left = contract["ends_at"] - now
            out.append((catalog.clock(left), "crit" if left < 300 else "warn", 26))
        out.append((contract["title"], "dim", 18))
        return card("OBJECTIF OK" if done else "CONTRAT", lines(*out),
                    edge="ok" if done and blink(now) else None)


class Status(Widget):
    name = "État du jeu"
    VIEWS = ("game", "fps", "server")

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.view = 0

    def fields(self, choices):
        return [self.choice("press", "Appui", self.settings.get("press", ""),
                            [["", "Changer de vue / reconnecter"], ["reconnect", "Reconnecter"]] + choices)]

    def action(self):
        chosen = self.get("press")
        return "" if chosen in ("", "reconnect") else chosen

    def down(self):
        chosen = self.get("press")
        if chosen == "reconnect" or (not chosen and self.env.frame() is None):
            self.env.reconnect()
        elif not chosen:
            self.view = (self.view + 1) % len(self.VIEWS)
        else:
            super().down()

    def spec(self, f, now):
        status = self.env.status()
        if f is None:
            text = {"refused": "PHRASE REFUSÉE", "waiting": "EN ATTENTE",
                    "connecting": "CONNEXION…"}.get(status, "HORS LIGNE")
            return card("JEU", lines((text, "crit" if status == "refused" else "dim", 26)), edge="off")
        view = self.VIEWS[self.view]
        if view == "game":
            if f.game.state == 2:
                text, color = "CHARGEMENT", "warn"
            elif f.game.state == 1:
                text, color = "MENU PRINCIPAL", "blue"
            elif f.game.menu_open:
                text, color = "MENU OUVERT", "blue"
            else:
                text, color = "EN JEU", "ok"
            return card("JEU", lines((text, color, 28)), edge=color)
        title = "FPS" if view == "fps" else "SERVEUR FPS"
        debug = self.env.debug()
        if debug is None:
            return card(title, lines(("DEBUG OFF", "dim", 26)))
        value = debug["fps"] if view == "fps" else debug["server_fps"]
        return card(title, lines(("—" if value is None else f"{value:.0f}", "text", 56)))


KEYS = {"trigger": Trigger, "state-toggle": StateToggle, "annunciator": Annunciator, "gauge": Gauge,
        "ship-status": ShipStatus, "boost": Boost, "flight-instrument": FlightInstrument,
        "master-mode": MasterMode, "operator-mode": OperatorMode, "quantum-drive": QuantumDrive,
        "navigation": Navigation, "pilot": Pilot, "mission": Mission, "status": Status}
