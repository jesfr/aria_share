"""Regex et logique gamelog_watcher : vrai extrait de Game.log + cas synthétiques."""
import json
import logging

import pytest

from conftest import FIXTURES

import core.gamelog_watcher as gw

GOLDEN = json.loads((FIXTURES / "gamelog_golden.json").read_text(encoding="utf-8"))
SAMPLE = (FIXTURES / "gamelog_sample.log").read_text(encoding="utf-8").splitlines()


def test_regex_counts_on_real_log():
    """Les regex doivent matcher exactement les comptes golden sur le vrai log."""
    counts = {k: 0 for k in GOLDEN}
    for line in SAMPLE:
        m = gw._RE_LINE.match(line)
        if not m:
            continue
        msg = m.group("msg")
        if gw._RE_LOGIN.search(msg):      counts["login"] += 1
        if gw._RE_KILL.search(msg):       counts["kill"] += 1
        if gw._RE_QT_ROUTE.search(msg):   counts["qt_route"] += 1
        if gw._RE_QT_DEST.search(msg):    counts["qt_dest"] += 1
        if gw._RE_QT_ARRIVED.search(msg): counts["qt_arrived"] += 1
        if gw._RE_ZONE_TYPE.search(msg):  counts["zone_type"] += 1
    assert counts == GOLDEN


def test_kill_regex_full_capture():
    m = gw._RE_KILL.search(
        "CActor::Kill: 'Pilote' [GEID 100000000001] killed by 'BadGuy' [GEID 99]"
        " using 'Weapon_Rifle' with damage type 'Bullet'")
    assert m and m.group("victim") == "Pilote" and m.group("killer") == "BadGuy"
    assert m.group("weapon") == "Weapon_Rifle" and m.group("dtype") == "Bullet"


def test_qt_route_regex():
    m = gw._RE_QT_ROUTE.search(
        "Projected Start Location is PYR2 L4 for route to destination pyro2")
    assert m and m.group("loc") == "PYR2 L4" and m.group("dest") == "pyro2"


def test_qt_dest_regex():
    m = gw._RE_QT_DEST.search("Player has selected point checkmate as their destination")
    assert m and m.group("dest") == "checkmate"


def test_death_updates_state_and_callback(gamelog_state):
    gw_ = gamelog_state
    events = []
    gw._callback = lambda ev, d: events.append((ev, d))
    try:
        gw_._process_line('nickname="Pilote" playerGEID=42', "t")
        gw_._process_line("CActor::Kill: 'Pilote' [GEID 42] killed by 'X' [GEID 9]"
                          " using 'W' with damage type 'D'", "t")
        assert gw_._state["deaths"] == 1
        assert gw_._state["last_death"]["killer"] == "X"
        assert events and events[0][0] == "death"
    finally:
        gw._callback = None


def test_zone_type_dedup_logs_once(gamelog_state, caplog):
    gw_ = gamelog_state
    with caplog.at_level(logging.INFO, logger="gamelog_watcher"):
        for _ in range(5):
            gw_._process_line("Entering Armistice Zone", "t")
    zone_logs = [r for r in caplog.records if "zone type" in r.getMessage()]
    assert len(zone_logs) == 1                      # le jeu ré-émet, on logge 1 fois
    assert gw_._state["zone_type"] == "Armistice Zone"


def test_prime_from_existing_no_replay(gamelog_state, tmp_path):
    """Le priming retient le login mais ne rejoue ni morts ni zones."""
    gw_ = gamelog_state
    log = tmp_path / "Game.log"
    log.write_text(
        '<2026-01-01T00:00:00.000Z> [N] nickname="Pilote" playerGEID=42\n'
        "<2026-01-01T00:00:01.000Z> [N] Entering Armistice Zone\n"
        "<2026-01-01T00:00:02.000Z> [N] CActor::Kill: 'Pilote' [GEID 42] killed by"
        " 'X' [GEID 9] using 'W' with damage type 'D'\n", encoding="utf-8")
    gw_._prime_from_existing(str(log))
    assert gw_._state["player_name"] == "Pilote"
    assert gw_._state["deaths"] == 0                # pas de replay
    assert gw_._state["zone_type"] is None


def test_reset_session(gamelog_state):
    gw_ = gamelog_state
    gw_._state["deaths"] = 3
    gw_._state["zone_type"] = "Armistice Zone"
    gw_._reset_session()
    assert gw_._state["deaths"] == 0 and gw_._state["zone_type"] is None
