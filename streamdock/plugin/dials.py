"""Les molettes : mêmes onglets et mêmes gestes que celles du StarDeck."""
import time

import catalog
from render import wrap
from widgets import Widget, blink, lines, rows

LONG_S = 0.6


def row(label, value):
    text, pct, level = value
    return label, text, level or "off", None if pct is None else round(pct)


class Dial(Widget):
    """Tourner, appuyer, appuyer longtemps, toucher le bandeau."""
    controllers = ("Knob",)
    tabs = ()
    push_field = False       # l'appui peut déclencher une action de jeu

    def __init__(self, settings, env):
        super().__init__(settings, env)
        start = self.settings.get("start")
        self.tab = self.tabs.index(start) if start in self.tabs else 0
        self.pushed_at = 0.0

    def fields(self, choices):
        out = []
        if len(self.tabs) > 1:
            options = [["", self.tabs[0]]] + [[t, t] for t in self.tabs[1:]]
            out.append(self.choice("start", "Onglet de départ", self.get("start"), options))
        if self.push_field:
            out.append(self.press_field(choices, "Style suivant"))
        return out

    def action(self):
        chosen = self.get("press") if self.push_field else ""
        return "" if chosen == "none" else chosen

    def confirming(self, now):
        return ""

    def step(self, delta):
        self.tab = (self.tab + delta) % len(self.tabs)

    def down(self):
        self.pushed_at = time.time()

    def up(self):
        if not self.pushed_at:
            return
        held = time.time() - self.pushed_at
        self.pushed_at = 0.0
        name = self.action()
        if name and self.guarded(name):
            if held >= catalog.CONFIRM_S:
                self.env.fire(self, name, 0)
        elif held >= LONG_S:
            self.long_push()
        elif name:
            self.env.fire(self, name, 0)
        else:
            self.push()

    def push(self):
        self.step(1)

    def long_push(self):
        self.tab = 0

    def rotate(self, ticks):
        self.step(1 if ticks > 0 else -1)

    def tap(self):
        self.step(1)

    def page(self, f, now):
        """(corps de l'image, alerte)."""
        raise NotImplementedError

    def screen(self, part, alert=False):
        return "dial", self.tabs[self.tab], self.tab, len(self.tabs), part, bool(alert)

    def spec(self, f, now):
        if f is None:
            return self.screen(lines(("HORS LIGNE", "dim", 24)))
        part, alert = self.page(f, now)
        return self.screen(part, alert)


class ShipDial(Dial):
    name = "Molette vaisseau"
    tabs = ("ALL", "DEF", "FUEL", "ARMS")
    push_field = True

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.style = 0
        self.alarms = set()

    def push(self):
        self.style = 1 - self.style

    def watch(self, f):
        """Un niveau qui devient critique ouvre son onglet, une fois."""
        critical = set()
        if "crit" in (catalog.shields(f)[2], catalog.hull(f)[2]) or \
                any(catalog.level(v) == "crit" for v in catalog.shield_faces(f).values()):
            critical.add("DEF")
        if "crit" in (catalog.h2(f)[2], catalog.qt(f)[2]):
            critical.add("FUEL")
        for name in sorted(critical - self.alarms):
            self.tab = self.tabs.index(name)
        self.alarms = critical

    def page(self, f, now):
        v = catalog.vehicle(f)
        if v is None:
            return lines(("PAS DE", "dim", 24), ("VAISSEAU", "dim", 24)), False
        self.watch(f)
        tab = self.tabs[self.tab]
        alert = tab in self.alarms and blink(now)
        sh, hu, h2, qt = catalog.shields(f), catalog.hull(f), catalog.h2(f), catalog.qt(f)
        if tab == "ALL":
            if self.style:
                return lines((v.name or v.class_name, "text", 26), (v.manufacturer, "dim", 18)), self.alarms
            return rows(row("BOUCL.", sh), row("COQUE", hu), row("H2", h2), row("QT", qt)), self.alarms
        if tab == "DEF":
            if self.style:
                return rows(row("BOUCL.", sh), row("COQUE", hu)), alert
            faces = tuple((n, catalog.level(x)) for n, x in catalog.shield_faces(f).items())
            return ("shields", faces, sh[0], f"COQUE {hu[0] or '—'}"), alert
        if tab == "FUEL":
            if self.style:
                pct = None if h2[1] is None else round(h2[1])
                return ("value", "H2", h2[0], h2[2] or "off", pct), alert
            return rows(row("H2", h2), row("QT", qt)), alert
        preset = f.weapons.preset_name if f.HasField("weapons") else ""
        decoy, noise = catalog.decoys(f)[0] or "—", catalog.noises(f)[0] or "—"
        if self.style:
            return lines((decoy, "text", 46), ("LEURRES", "dim", 18), (f"BRUIT {noise}", "dim", 20)), False
        out = [(f"LEURRES {decoy}", "text", 26), (f"BRUIT {noise}", "text", 26)]
        return lines(*([(preset, "ok", 20)] if preset else []) + out), False


class NavigationDial(Dial):
    name = "Molette navigation"
    tabs = ("LOC", "QT")
    TRAVEL = ("eta", "distance", "speed")

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.zoom = 0
        self.travel = 0
        self.busy = False

    def long_push(self):
        self.tab, self.zoom, self.travel = 0, 0, 0

    def rotate(self, ticks):
        delta = 1 if ticks > 0 else -1
        if self.tabs[self.tab] == "LOC":
            self.zoom = max(0, self.zoom - delta)
        else:
            self.travel = (self.travel + delta) % len(self.TRAVEL)

    def page(self, f, now):
        q = catalog.quantum(f)
        busy = bool(q and q["busy"])
        if busy != self.busy:
            self.tab = 1 if busy else 0          # le saut prend la main
            self.busy = busy
        if self.tabs[self.tab] == "LOC":
            chain = catalog.places(f)
            if not chain:
                return lines(("—", "dim", 40)), False
            self.zoom = min(self.zoom, len(chain) - 1)
            index = len(chain) - 1 - self.zoom
            law = catalog.law(f)
            out = [(chain[index], "text", 26)]
            if index:
                out.append((chain[index - 1], "dim", 19))
            if law and law[0]:
                out.append((law[0], "dim", 16))
            if law and law[1]:
                out.append(("ARMISTICE", "blue", 18))
            return lines(*out), False
        if q is None:
            return lines(("---", "dim", 40)), False
        if q["travel"]:
            which = self.TRAVEL[self.travel]
            if which == "eta":
                value = "—" if q["eta"] is None else catalog.clock(q["eta"])
            elif which == "distance":
                d = q["distance"]
                value = "—" if d is None else f"{d / 1e9:.2f} Gm" if d >= 1e9 else f"{d / 1000:.0f} km"
            else:
                i = catalog.instruments(f)
                value = "—" if i is None else f"{i.speed / 1000:.0f} km/s"
            return lines((q["phase"], q["color"], 20), (value, "text", 40), (q["destination"], "dim", 18)), False
        out = [(q["phase"], q["color"], 28)]
        if q["progress"] is not None:
            out.append((f"{q['progress']}%", "text", 34))
        if q["destination"]:
            out.append((q["destination"], "dim", 18))
        return lines(*out), False


class PilotDial(Dial):
    name = "Molette pilote"
    tabs = ("PILOT", "LAW", "SEAT")

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.ladder = False

    def long_push(self):
        self.tab, self.ladder = 0, False

    def rotate(self, ticks):
        if self.tabs[self.tab] == "PILOT":
            self.ladder = not self.ladder

    def page(self, f, now):
        tab = self.tabs[self.tab]
        who, law = catalog.pilot(f), catalog.law(f)
        if tab == "PILOT":
            crime = who[1] if who else None
            if self.ladder:
                return ("ladder", crime), False
            return ("emblem", crime, who[0] if who else "", bool(law and law[1])), False
        if tab == "LAW":
            if law is None:
                return lines(("—", "dim", 40)), False
            return lines((law[0] or "AUCUNE LOI", "text", 24),
                         ("ARMISTICE" if law[1] else "ZONE LIBRE", "blue" if law[1] else "warn", 24)), False
        seat = catalog.seat(f)
        if seat is None:
            return lines(("—", "dim", 40)), False
        return lines((seat[0], "text", 28), (seat[1], "dim", 22), (seat[2], "ok", 20)), False


class MissionDial(Dial):
    name = "Molette mission"
    tabs = ("MSN", "OBJ")

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.scroll = 0
        self.objective = None
        self.show_until = 0.0
        self.back_to = 0

    def long_push(self):
        self.tab, self.scroll = 0, 0

    def rotate(self, ticks):
        if self.tabs[self.tab] == "OBJ":
            self.scroll = max(0, self.scroll + (1 if ticks > 0 else -1))

    def page(self, f, now):
        contract = self.env.contract(f)
        if not contract:
            return lines(("AUCUN", "dim", 24), ("CONTRAT", "dim", 24)), False
        if contract["objective"] != self.objective:
            if self.objective is not None:
                self.back_to, self.tab, self.show_until, self.scroll = self.tab, 1, now + 5, 0
            self.objective = contract["objective"]
        elif self.show_until and now >= self.show_until:
            self.tab, self.show_until = self.back_to, 0.0
        if self.tabs[self.tab] == "OBJ":
            text = wrap(contract["objective"] or contract["title"], 21)
            self.scroll = min(self.scroll, max(0, len(text) - 4))
            return lines(*[(t, "text", 21) for t in text[self.scroll:self.scroll + 4]]), False
        out = [(contract["title"], "dim", 18), (f"{contract['done']}/{contract['total']}", "text", 40)]
        if contract.get("ends_at"):
            left = contract["ends_at"] - now
            out.append((catalog.clock(left), "crit" if left < 300 else "warn", 24))
        return lines(*out), False


class InstrumentsDial(Dial):
    name = "Molette instruments"
    tabs = ("ALL", "CAP", "VITESSE", "ALT", "ATMO", "G")
    push_field = True

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.style = 0

    def push(self):
        self.style = 1 - self.style

    def page(self, f, now):
        i = catalog.instruments(f)
        if i is None:
            return lines(("HORS", "dim", 24), ("PILOTAGE", "dim", 24)), False
        terrain = i.radar_altitude < 150 and i.vertical_speed_indicator < -10
        flight = "ESPACE" if i.atmospheric_density <= 0 else \
            "BASSE ALT." if i.radar_altitude < 500 else "ATMOSPHÈRE"
        alert = terrain and blink(now)
        note = ("TERRAIN !", "crit", 22) if terrain else (flight, "dim", 18)
        speed, hdg = catalog.speed(f)[0], catalog.heading(f)[0]
        alt, radar = catalog.altitude(f)[0], catalog.radar_altitude(f)[0]
        vertical, air, g = catalog.vertical_speed(f)[0], catalog.atmosphere(f)[0], catalog.gforce(f)[0]
        tab = self.tabs[self.tab]
        if tab == "ALL":
            data = (("CAP", hdg), ("M/S", speed), ("ALT", alt), ("RADAR", radar), ("VERT", vertical), ("G", g))
            return rows(*[(a, b, "ok", None) for a, b in data]), terrain
        if tab == "CAP" and not self.style:
            return ("compass", round(i.heading)), alert
        if tab == "ALT":
            first, second = (radar, "RADAR") if self.style else (alt, "MER")
            return lines((first, "text", 38), (second, "dim", 17), (f"{vertical} m/s", "ok", 22), note), alert
        label, value = {"CAP": ("CAP", hdg), "VITESSE": ("M/S", speed), "ATMO": ("KG/M³", air),
                        "G": ("FORCE G", g)}[tab]
        return lines((value or "—", "text", 40), (label, "dim", 18), note), alert


class MasterModeDial(Dial):
    name = "Molette mode maître"
    tabs = ("MODE",)

    def rotate(self, ticks):
        self.env.fire(self, "v_master_mode_set_nav" if ticks > 0 else "v_master_mode_set_scm", 0)

    def up(self):
        if self.pushed_at:
            self.pushed_at = 0.0
            self.tap()

    def tap(self):
        self.env.fire(self, "v_master_mode_cycle", 0)

    def page(self, f, now):
        current = catalog.master_mode(f)
        if current is None:
            return lines(("—", "dim", 44)), False
        name, _, changing = current
        color = "dim" if changing and not blink(now) else "ok"
        return lines(("< SCM        NAV >", "dim", 17), (name, color, 52)), False


class GameDial(Dial):
    name = "Molette jeu"
    tabs = ("STATE", "PERF", "LOAD", "NET")
    WINDOWS = ((10, "10 s"), (60, "60 s"), (300, "5 min"))

    def __init__(self, settings, env):
        super().__init__(settings, env)
        self.window = 1
        self.frame_time_first = False

    def rotate(self, ticks):
        if self.tabs[self.tab] in ("PERF", "NET"):
            self.window = max(0, min(2, self.window + (1 if ticks > 0 else -1)))

    def long_push(self):
        if self.tabs[self.tab] == "PERF":
            self.frame_time_first = not self.frame_time_first
        else:
            self.tab = 0

    def tap(self):
        if self.tabs[self.tab] in ("PERF", "NET"):
            self.env.reset_history()
        else:
            self.step(1)

    def spec(self, f, now):
        if f is None:
            return "dial", "NET", 3, 4, lines(("LIAISON", "dim", 22), ("HORS LIGNE", "crit", 24)), False
        return super().spec(f, now)

    def page(self, f, now):
        tab = self.tabs[self.tab]
        debug = self.env.debug()
        if tab == "STATE":
            state = "CHARGEMENT" if f.game.state == 2 else "MENU PRINCIPAL" if f.game.state == 1 \
                else "PAUSE" if f.game.menu_open else "EN JEU"
            return lines((state, "ok", 28), (f.game.game_mode, "dim", 18)), False
        if debug is None:
            return lines(("DEBUG OFF", "dim", 24), ("Game Telemetry", "dim", 16), ("Debug Info", "dim", 16)), False
        seconds, label = self.WINDOWS[self.window]
        if tab == "PERF":
            key, unit = ("frame_ms", "ms") if self.frame_time_first else ("fps", "fps")
            current = debug[key]
            text = "—" if current is None else f"{current:.0f}"
            return ("trace", self.env.history(key, seconds), text, unit, label), False
        if tab == "LOAD":
            def ms(v):
                return "—" if v is None else f"{v:.1f} ms"
            vram = debug["vram"]
            share = round(100 * vram[0] / vram[1]) if vram and vram[1] else None
            return rows(("JEU", ms(debug["main_ms"]), "ok", None), ("RENDU", ms(debug["render_ms"]), "ok", None),
                        ("GPU", ms(debug["gpu_ms"]), "ok", None),
                        ("VRAM", f"{vram[0] / 1024:.1f}G" if vram else "—", "ok", share)), False
        ping, server, loss = debug["ping"], debug["server_fps"], debug["loss"]
        text = "—" if ping is None else f"{ping:.0f}"
        footer = f"srv {server:.0f} · perte {loss:.0f}%" if server is not None and loss is not None else label
        return ("trace", self.env.history("ping", seconds), text, "ms", footer), False


DIALS = {"encoder-ship": ShipDial, "encoder-navigation": NavigationDial, "encoder-pilot": PilotDial,
         "encoder-mission": MissionDial, "encoder-instruments": InstrumentsDial,
         "encoder-master-mode": MasterModeDial, "encoder-game": GameDial}
