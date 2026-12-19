"""Plugin StreamDock « StarDeck » (streamdock/) : affichage, gestes, installation."""
import base64
import io
import json
import os
import sys
import time

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "streamdock", "plugin"))
sys.path.insert(0, os.path.join(ROOT, "streamdock"))

import catalog  # noqa: E402
import deck as deck_module  # noqa: E402
import dials  # noqa: E402
import install  # noqa: E402
import render  # noqa: E402
import widgets  # noqa: E402
from game import Game  # noqa: E402
from tests.fake_game import PASSPHRASE, FakeGame, frame  # noqa: E402


def wait(condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def full_frame(**kwargs):
    """Trame avec tous les sous-messages que lisent les touches."""
    f = frame(**kwargs)
    s = f.vehicle.state
    s.lights_enabled = True
    i = s.flight.instruments
    i.speed, i.heading, i.radar_altitude, i.atmospheric_density = 212, 93, 1800, 1.1
    i.g_meter.current, i.g_meter.max = 2.0, 9.0
    i.boost.reserves = 0.6
    s.flight.state.gear = 3
    s.flight.settings.ifcs_coupled.enabled = True
    s.doors.open_state = 2
    s.quantum_travel.destination.display_name = "Lorville"
    f.weapons.settings.gimbals_locked = False
    f.weapons.preset_name = "Toutes les armes"
    a = f.actor.state
    a.operator_mode, a.crew_role, a.crime_stat, a.player_name, a.uec_balance = 2, 1, 2, "Pilote", 1234567
    for name in ("Stanton", "Hurston", "Lorville"):
        a.location.hierarchy.add(display_name=name)
    a.location.armistice_zone = True
    a.tracked_contract.revision = 1
    a.tracked_contract.details.title = "Livraison"
    a.tracked_contract.details.current_objective.text = "Déposer le colis au comptoir de la tour"
    a.tracked_contract.details.objectives_total = 3
    f.game.debug.fps = 90
    f.game.debug.network.ping_ms = 40
    f.game.debug.server.fps = 30
    return f


class Fixed:
    """Jeu simulé sans réseau."""

    def __init__(self, f=None):
        self.f, self.status, self.overrides = f, "connected", {}
        self.contract = {"id": "c", "title": "Livraison", "objective": "Déposer le colis", "done": 0,
                         "total": 3, "ends_at": time.time() + 600}
        self.objective_done_until = 0.0
        self.actions, self.actions_listed, self.calls, self.error, self.reconnects = {}, True, [], "", 0

    def frame(self):
        return self.f

    def debug(self):
        return Game._read_debug(self.f.game.debug) if self.f and self.f.game.HasField("debug") else None

    def history(self, key, seconds):
        return (30, 60, 45)

    def reset_history(self):
        pass

    def reconnect(self):
        self.reconnects += 1

    def trigger(self, name, hold_ms=0):
        self.calls.append((name, hold_ms))
        return self.error

    def set_overrides(self, values):
        self.overrides = dict(values or {})


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    for module in (deck_module, dials, widgets):
        monkeypatch.setattr(module.time, "time", lambda: now[0])
    return now


def make(tmp_path, game):
    sent = []
    deck = deck_module.Deck(sent.append, game, render.Icons(str(tmp_path)), "plug", run=lambda fn: fn())
    return deck, sent


def appear(deck, kind, context="k1", controller=None, **settings):
    if controller is None:
        controller = "Knob" if kind.startswith("encoder-") else "Keypad"
    deck.handle({"event": "willAppear", "context": context, "action": "com.ariashare.telemetry." + kind,
                 "payload": {"settings": settings, "controller": controller}})
    return deck.widgets[context]


def send(deck, event, context="k1", **payload):
    deck.handle({"event": event, "context": context, "payload": payload})


def press(deck, context="k1", held=0.1, clock=None, kind="key"):
    send(deck, f"{kind}Down", context)
    if clock:
        clock[0] += held
    send(deck, f"{kind}Up", context)


def images(sent):
    return [m for m in sent if m["event"] == "setImage"]


def every_widget():
    for kind, cls in deck_module.KINDS.items():
        for item in (cls.items or [None]):
            yield kind, ({"item": item} if item else {})


@pytest.mark.parametrize("make_frame", [lambda: None, frame, full_frame])
def test_every_key_and_every_knob_tab_renders(tmp_path, make_frame, caplog):
    deck, sent = make(tmp_path, Fixed(make_frame()))
    count = 0
    for kind, settings in every_widget():
        appear(deck, kind, f"c{count}", **settings)
        count += 1
    deck.refresh()
    for turn in range(6):
        for context, widget in list(deck.widgets.items()):
            if isinstance(widget, dials.Dial) and widget.kind != "encoder-master-mode":
                if turn % 2 and hasattr(widget, "style"):
                    widget.style = 1
                widget.step(1)
        deck.refresh()
    assert not [r for r in caplog.records if r.levelname == "ERROR"]
    assert len({m["context"] for m in images(sent)}) == count
    for message in images(sent):
        png = message["payload"]["image"].split(",", 1)[1]
        knob = deck.widgets[message["context"]].on_knob
        assert Image.open(io.BytesIO(base64.b64decode(png))).size == ((176, 112) if knob else (144, 144))


def test_game_action_on_a_knob_is_wide_and_turns(tmp_path):
    game = Fixed(full_frame())
    deck, sent = make(tmp_path, game)
    appear(deck, "trigger", controller="Knob", action="v_lights", left="v_a", right="v_b")
    deck.refresh()
    png = images(sent)[0]["payload"]["image"].split(",", 1)[1]
    assert Image.open(io.BytesIO(base64.b64decode(png))).size == (176, 112)
    send(deck, "dialRotate", ticks=1)
    send(deck, "dialRotate", ticks=-1)
    assert [c[0] for c in game.calls] == ["v_b", "v_a"]


def test_image_is_only_resent_when_the_value_changes(tmp_path):
    game = Fixed(frame(hull=1.0))
    deck, sent = make(tmp_path, game)
    appear(deck, "gauge", item="hull")
    deck.refresh(1000)
    deck.refresh(1001)
    assert len(images(sent)) == 1
    game.f = frame(hull=0.4)
    deck.refresh(1002)
    assert len(images(sent)) == 2


def test_display_updates_never_trigger_an_action(tmp_path):
    game = Fixed(full_frame(shields=(0.0, 0.0, 0.0, 0.0), hull=0.05, decoy=0))
    deck, _ = make(tmp_path, game)
    for i, (kind, settings) in enumerate(every_widget()):
        appear(deck, kind, f"c{i}", **settings)
        send(deck, "propertyInspectorDidAppear", f"c{i}")
    for t in range(12):
        deck.refresh(1000 + t / 2)
    assert game.calls == []


def test_key_presses(tmp_path, clock):
    game = Fixed(full_frame())
    deck, _ = make(tmp_path, game)
    for i, (kind, settings) in enumerate((
            ("state-toggle", {"item": "gear"}), ("gauge", {"item": "decoy"}),
            ("state-toggle", {"item": "lights", "press": "none"}), ("annunciator", {}),
            ("quantum-drive", {}), ("master-mode", {"mode": "toggle"}), ("operator-mode", {}))):
        appear(deck, kind, f"k{i}", **settings)
        press(deck, f"k{i}")
    assert [c[0] for c in game.calls] == [
        "v_toggle_landing_system", "v_weapon_countermeasure_decoy_launch", "v_toggle_qdrive_engagement",
        "v_master_mode_set_nav", "v_operator_mode_cycle_forward"]


def test_dangerous_or_confirmed_action_needs_a_long_press(tmp_path, clock):
    game = Fixed(full_frame())
    deck, _ = make(tmp_path, game)
    appear(deck, "trigger", "eject", action="v_eject")
    appear(deck, "trigger", "gear", action="v_toggle_landing_system", confirm="on")
    for context in ("eject", "gear"):
        press(deck, context, held=0.5, clock=clock)
    assert game.calls == []
    for context in ("eject", "gear"):
        press(deck, context, held=1.6, clock=clock)
    assert [c[0] for c in game.calls] == ["v_eject", "v_toggle_landing_system"]


def test_navigation_key_zooms_out_and_back(tmp_path, clock):
    deck, _ = make(tmp_path, Fixed(full_frame()))
    nav = appear(deck, "navigation")
    assert "Lorville" in str(deck.spec(nav, clock[0]))
    press(deck, held=0.1, clock=clock)
    assert deck.spec(nav, clock[0])[2][0][1][0][0] == "Hurston"
    press(deck, held=0.8, clock=clock)
    assert deck.spec(nav, clock[0])[2][0][1][0][0] == "Lorville"


def test_knob_turn_push_long_push_and_tap(tmp_path, clock):
    game = Fixed(full_frame())
    deck, _ = make(tmp_path, game)
    ship = appear(deck, "encoder-ship")
    send(deck, "dialRotate", ticks=1)
    send(deck, "dialRotate", ticks=1)
    assert ship.tabs[ship.tab] == "FUEL"
    press(deck, held=0.1, clock=clock, kind="dial")
    assert ship.style == 1 and ship.tabs[ship.tab] == "FUEL"
    press(deck, held=0.8, clock=clock, kind="dial")
    assert ship.tabs[ship.tab] == "ALL"
    send(deck, "touchTap")
    assert ship.tabs[ship.tab] == "DEF"
    assert game.calls == []


def test_master_mode_knob(tmp_path, clock):
    game = Fixed(full_frame())
    deck, _ = make(tmp_path, game)
    appear(deck, "encoder-master-mode")
    send(deck, "dialRotate", ticks=2)
    send(deck, "dialRotate", ticks=-1)
    press(deck, kind="dial", clock=clock)
    assert [c[0] for c in game.calls] == [
        "v_master_mode_set_nav", "v_master_mode_set_scm", "v_master_mode_cycle"]


def test_critical_level_opens_its_tab_once(tmp_path):
    game = Fixed(full_frame())
    deck, _ = make(tmp_path, game)
    ship = appear(deck, "encoder-ship")
    deck.refresh(1000)
    game.f = full_frame(hull=0.1)
    deck.refresh(1001)
    assert ship.tabs[ship.tab] == "DEF"
    send(deck, "dialRotate", ticks=-1)
    deck.refresh(1002)
    assert ship.tabs[ship.tab] == "ALL"


def test_quantum_travel_takes_over_the_navigation_knob(tmp_path):
    game = Fixed(full_frame())
    deck, _ = make(tmp_path, game)
    nav = appear(deck, "encoder-navigation")
    deck.refresh(1000)
    assert nav.tabs[nav.tab] == "LOC"
    game.f = full_frame(qd_state=4)
    deck.refresh(1001)
    assert nav.tabs[nav.tab] == "QT"
    game.f = full_frame()
    deck.refresh(1002)
    assert nav.tabs[nav.tab] == "LOC"


def test_refusal_is_shown_on_the_key(tmp_path):
    game = Fixed(full_frame())
    game.error = "ACTIONS NON ACTIVÉES"
    deck, sent = make(tmp_path, game)
    appear(deck, "trigger", action="v_invoke_ping", hold_ms="500")
    deck.refresh()
    press(deck)
    assert game.calls == [("v_invoke_ping", 500)]
    assert any(m["event"] == "showAlert" for m in sent)
    deck.refresh()
    assert len(images(sent)) == 2


def test_inspector_saves_key_and_global_settings(tmp_path):
    deck, sent = make(tmp_path, Fixed())
    appear(deck, "gauge")
    send(deck, "sendToPlugin", "pi", key="item", value="qt", targetContext="k1")
    send(deck, "sendToPlugin", "pi", key="passphrase", value="x", targetContext="k1", **{"global": True})
    assert {"event": "setSettings", "context": "k1", "payload": {"item": "qt"}} in sent
    assert {"event": "setGlobalSettings", "context": "plug", "payload": {"passphrase": "x"}} in sent


def test_passphrase_is_asked_only_when_the_game_refuses_it(tmp_path):
    game = Fixed()
    deck, sent = make(tmp_path, game)
    appear(deck, "gauge")
    for status, expected in (("connected", False), ("unreachable", False), ("refused", True)):
        game.status = status
        send(deck, "propertyInspectorDidAppear")
        keys = [f["key"] for f in sent[-1]["payload"]["fields"]]
        assert ("passphrase" in keys) is expected, status


def test_reads_the_game_and_triggers_through_the_official_service(tmp_path):
    server = FakeGame()
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"telemetry_port": server.port, "telemetry_passphrase": PASSPHRASE}))
    game = Game(str(config))
    try:
        game.tick(time.time())
        assert wait(lambda: game.frame() is not None and game.actions)
        assert game.actions["v_invoke_ping"] is True
        assert catalog.STATES["pwr_shields"][1](game.frame()) == "on"
        assert server.actions_called == []
        assert game.trigger("v_toggle_landing_system") == ""
        assert server.actions_called == ["v_toggle_landing_system"]
        server.trigger_status = 2
        assert game.trigger("nope") != ""
    finally:
        game.close()
        server.close()


def test_install_builds_a_self_contained_stardeck_plugin(tmp_path):
    icons = tmp_path / "stardeck"
    (icons / "derived").mkdir(parents=True)
    Image.new("RGBA", (144, 144)).save(icons / "derived" / "gear_on.png")
    target = tmp_path / "out"
    assert install.install(str(target), str(icons)) == ["derived"]
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["Name"] == "ARIA Share"
    knobs = [a["UUID"] for a in manifest["Actions"] if a["Controllers"] == ["Knob"]]
    assert len(knobs) == 7 and len(manifest["Actions"]) == 21
    for name in ("main.py", "deck.py", "widgets.py", "dials.py", "sdk/client.py", "sdk/LICENSE",
                 "run_plugin.bat", "local.json"):
        assert (target / name).exists(), name
