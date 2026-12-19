import threading
import time
from pathlib import Path

import pytest

from core import telemetry
from core.telemetry import alerts, answers, snapshot
from tests.fake_game import PASSPHRASE, FakeGame, frame

ROOT = Path(__file__).resolve().parent.parent


def snap(**kw):
    return snapshot.build(frame(**kw), {})


def wait_for(condition, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def telemetry_threads():
    return [t for t in threading.enumerate() if t.name == "telemetry" and t.is_alive()]


@pytest.fixture
def game():
    g = FakeGame()
    yield g
    telemetry.stop()
    g.close()


def start(game, events, passphrase=PASSPHRASE, **extra):
    cfg = {"telemetry_port": game.port, "telemetry_passphrase": passphrase, **extra}
    assert telemetry.start(cfg, lambda event, data: events.append((event, data)))


# ── Trame → dictionnaire ──────────────────────────────────────────────────

def test_values_become_percentages_and_faces_are_named():
    v = snap(shields=(1.0, 0.5, 0.25, 0.0), hull=0.8, h2=0.42)["vehicle"]
    assert v["shields"]["faces"] == {"avant": 100, "arrière": 50, "gauche": 25, "droit": 0}
    assert (v["hull"], v["h2"], v["master"]) == (80, 42, "scm")


def test_absent_data_is_none_not_zero():
    s = snap(vehicle=False, locomotion=1)
    assert s["vehicle"] is None and s["weapons"] is None
    assert snapshot.flight_mode(s) == "sol"


@pytest.mark.parametrize("kw,mode", [({"master": 1}, "nav"), ({"master": 2}, "scm"),
                                     ({"qd_state": 4}, "quantum"), ({"master": 0}, "vaisseau"),
                                     ({"game_state": 1}, "inconnu")])
def test_flight_mode(kw, mode):
    assert snapshot.flight_mode(snap(**kw)) == mode


def test_two_face_ship():
    assert list(snap(shields=(0.9, 0.3))["vehicle"]["shields"]["faces"]) == ["avant", "arrière"]


# ── Alertes ───────────────────────────────────────────────────────────────

CFG = alerts.settings(None)


def test_alert_once_then_critical_then_rearm():
    engine = alerts.AlertEngine()
    low = snap(shields=(0.4, 1, 1, 1))
    assert [a["phrase"] for a in engine.evaluate(low, CFG, 100)] == ["Bouclier avant faible."]
    assert engine.evaluate(low, CFG, 101) == []
    crit = snap(shields=(0.1, 1, 1, 1))
    assert [a["gravite"] for a in engine.evaluate(crit, CFG, 120)] == ["critical"]
    assert engine.active == {"Bouclier avant": "critical"}
    assert engine.evaluate(snap(), CFG, 130) == [] and engine.active == {}
    assert len(engine.evaluate(low, CFG, 140)) == 1


def test_no_shield_alert_in_nav_or_quantum():
    for kw in ({"master": 1}, {"qd_state": 4}):
        engine = alerts.AlertEngine()
        assert engine.evaluate(snap(shields=(0, 0, 0, 0), **kw), CFG, 100) == []


def test_missile_and_empty_countermeasures():
    engine = alerts.AlertEngine()
    out = engine.evaluate(snap(misl=5, decoy=0), CFG, 100)
    assert [a["phrase"] for a in out] == ["Alerte missile !", "Leurres épuisés !"]
    assert engine.evaluate(snap(misl=5, decoy=0), CFG, 101) == []
    assert engine.evaluate(snap(misl=2, decoy=0), CFG, 102) == []  # « éteint » n'est pas une alerte


def test_nothing_outside_the_game_and_ship_change_rearms():
    engine = alerts.AlertEngine()
    assert engine.evaluate(snap(h2=0.05, game_state=2), CFG, 100) == []
    assert len(engine.evaluate(snap(h2=0.05), CFG, 101)) == 1
    assert len(engine.evaluate(snap(h2=0.05, class_name="MISC_Prospector"), CFG, 130)) == 1


def test_disabled_warning_level_does_not_repeat_the_critical_one():
    engine = alerts.AlertEngine()
    cfg = alerts.settings({"hull_warn": 0, "hull_crit": 40})
    spoken = [a for i, hull in enumerate((0.39, 0.41, 0.39, 0.41, 0.39))
              for a in engine.evaluate(snap(hull=hull), cfg, 100 + 20 * i)]
    assert [a["phrase"] for a in spoken] == ["Coque critique !"]
    assert engine.evaluate(snap(hull=0.60), cfg, 300) == []
    assert len(engine.evaluate(snap(hull=0.39), cfg, 320)) == 1


def test_saving_unrelated_settings_does_not_replay_alerts(game):
    events = []
    game.kwargs = {"h2": 0.05}
    start(game, events)
    assert wait_for(lambda: any(e == "alert" for e, _ in events))
    telemetry.set_thresholds({"font_size": 12})
    time.sleep(0.5)
    assert len([1 for e, _ in events if e == "alert"]) == 1


def test_bad_user_thresholds_are_ignored():
    s = alerts.settings({"hull_warn": 250, "h2_warn": "x", "missile": "oui", "qt_warn": 33, "bidon": 1})
    assert (s["hull_warn"], s["h2_warn"], s["missile"], s["qt_warn"]) == (75, 25, True, 33)
    assert "bidon" not in s


# ── Questions locales ─────────────────────────────────────────────────────

@pytest.mark.parametrize("text,topic", [
    ("Quel est l'état de mes boucliers ?", "shields"),
    ("boucliers ?", "shields"),
    ("il me reste combien de leurres", "decoy"),
    ("on arrive dans combien de temps", "eta"),
    ("où suis-je", "location"),
    ("rapport", "report"),
    ("état du vaisseau", "report"),
    ("niveau de carburant", "h2"),
    ("combien de carburant quantique il me reste", "qt"),
])
def test_questions_recognised(text, topic):
    assert answers.topic_of(text) == topic


@pytest.mark.parametrize("text", [
    "boucliers avant",                       # commande clavier
    "mets l'énergie dans les boucliers",
    "quel est le raccourci pour les boucliers",
    "combien coûte un bouclier taille 2",
    "quel est le meilleur bouclier pour mon Cutlass",
    "où acheter du carburant quantique",
    "quelle est la coque d'un Cutlass Black",
])
def test_commands_and_catalogue_questions_are_left_alone(text):
    assert answers.topic_of(text) is None


def test_answers():
    s = snap(shields=(0.4, 1, 1, 1), decoy=12)
    assert answers.answer("shields", s).startswith("Boucliers à 85 pour cent : avant 40")
    assert answers.answer("decoy", s) == "Il reste 12 leurres."
    assert answers.answer("shields", None) == "La télémétrie n'est pas connectée."
    assert answers.answer("location", None) is None


# ── Bout en bout avec le faux jeu ─────────────────────────────────────────

def test_stream_gives_values_alerts_and_answers(game):
    events = []
    game.kwargs = {"shields": (0.1, 1, 1, 1)}
    start(game, events)
    assert wait_for(lambda: any(e == "alert" for e, _ in events))
    assert wait_for(lambda: any(e == "values" for e, _ in events))
    zones = {z["name"]: z["value"] for z in telemetry.hud_zones()}
    assert zones["Bouclier avant"] == "10%" and zones["H2 Fuel"] == "90%"
    assert telemetry.get_active_alert_zones() == {"Bouclier avant": "critical"}
    assert telemetry.flight_mode() == "scm"
    assert "10" in telemetry.try_answer("état de mes boucliers")
    assert game.actions_called == []  # lecture seule


def test_stale_values_disappear_when_frames_stop(game):
    events = []
    start(game, events)
    assert wait_for(lambda: telemetry.get_snapshot() is not None)
    game.kwargs = None
    assert wait_for(lambda: telemetry.get_snapshot() is None, timeout=4)
    assert telemetry.hud_zones() == [] and telemetry.flight_mode() == "inconnu"


def test_wrong_passphrase_is_reported_and_not_retried(game):
    events = []
    start(game, events, passphrase="faux")
    assert wait_for(lambda: telemetry.get_status()["state"] == "refused")
    time.sleep(2.0)
    assert game.streams == 0 and telemetry_threads() == []


def test_game_closed_then_disabled():
    events = []
    assert telemetry.start({"telemetry_port": 1}, lambda e, d: events.append((e, d)))
    assert wait_for(lambda: telemetry.get_status()["state"] == "unreachable")
    t0 = time.time()
    telemetry.stop()
    assert time.time() - t0 < 0.5
    assert wait_for(lambda: not telemetry_threads())
    assert telemetry.start({"telemetry_enabled": False}, lambda e, d: None) is False
    assert telemetry.get_status()["state"] == "disabled"


def test_restarts_never_pile_up_threads(game):
    for _ in range(5):
        start(game, [])
    assert wait_for(lambda: len(telemetry_threads()) == 1)
    telemetry.stop()
    assert wait_for(lambda: not telemetry_threads())


def test_connection_test_button(game):
    assert telemetry.test_connection(game.port, PASSPHRASE)[0] is True
    ok, message = telemetry.test_connection(game.port, "faux")
    assert ok is False and "Phrase de passe" in message


def test_no_values_in_the_log(game, caplog):
    caplog.set_level("DEBUG")
    events = []
    game.kwargs = {"h2": 0.0731}
    start(game, events)
    assert wait_for(lambda: any(e == "alert" for e, _ in events))
    assert "Bearer" not in caplog.text
    assert "7.3" not in caplog.text and "hydrogène" not in caplog.text


@pytest.mark.parametrize("module", ["core/ai.py", "core/llm.py", "core/screen_parser.py",
                                    "core/starhead.py", "core/sc_api.py", "core/rsi_profile.py"])
def test_cloud_modules_never_import_telemetry(module):
    """Licence SDK section 5 : la télémétrie reste sur le PC."""
    assert "telemetry" not in (ROOT / module).read_text(encoding="utf-8")
