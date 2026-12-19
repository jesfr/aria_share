"""
gamelog_watcher sur de vraies lignes SC 4.x (fixture gamelog_sample_4x.log,
extraite du Game.log de l'utilisateur : sessions du 28/03, 05/04 et 23/09).

Chaque session est rejouee separement (reset entre deux) et comparee a ce qui
s'est reellement passe en jeu ce jour-la.
"""
import pytest

from conftest import FIXTURES

import core.gamelog_watcher as gw

SAMPLE = (FIXTURES / "gamelog_sample_4x.log").read_text(encoding="utf-8").splitlines()


def _replay(gw_, day):
    events = []
    gw._callback = lambda ev, d: events.append((ev, d))
    try:
        for line in SAMPLE:
            m = gw_._RE_LINE.match(line)
            if m and m.group("ts").startswith(day):
                gw_._process_line(m.group("msg"), m.group("ts"))
    finally:
        gw._callback = None
    return gw_.get_player_state(), events


def _names(events, kind):
    return [d for ev, d in events if ev == kind]


# ── Sessions reelles ──────────────────────────────────────────────────────────

def test_session_pyro_golem_destroyed(gamelog_state):
    """28/03 : primes dans Pyro en F8C, puis Golem detruit a ~134 m/s dans pyro2."""
    s, ev = _replay(gamelog_state, "2026-03-28")
    assert s["missions_completed"] == 4          # Kobo Berrett, Maris Adwick, Swift Reprisal, Need a hitter
    assert s["missions_abandoned"] >= 1          # "Deep space hit" quitte (PlayerLeft)
    assert s["missions_started"] == 6            # 7 notifications "Accepted" dont 1 re-acceptation (meme MissionId)
    assert s["quantum_jumps"] == 6
    assert s["ship_display_name"] == "Drake Golem"
    assert s["current_ship"] == "DRAK_Golem"
    destroyed = _names(ev, "ship_destroyed")
    assert len(destroyed) == 1
    assert destroyed[0]["ship"] == "DRAK_Golem"
    assert destroyed[0]["zone"] == "pyro2"
    assert destroyed[0]["speed"] == 134
    assert s["deaths"] == 0                      # une destruction n'est pas une mort confirmee


def test_session_injuries_and_blueprints(gamelog_state):
    """05/04 : 3 Sweep and Clear, 2 blessures bras gauche, set Antium Moss Camo."""
    s, ev = _replay(gamelog_state, "2026-04-05")
    injuries = _names(ev, "injury")
    assert [(i["severity"], i["part"], i["tier"]) for i in injuries] == [
        ("Minor", "Left arm", 3), ("Moderate", "Left arm", 2)]
    assert [b["name"] for b in _names(ev, "blueprint")] == [
        "Antium Helmet Moss Camo", "Antium Legs Moss Camo", "Antium Core Moss Camo"]
    assert s["missions_started"] == 3 and s["missions_completed"] == 3
    assert s["active_contracts"] == []
    # "Projected Start Location is Cellin" : l'ancienne regex rejetait "Cellin"
    assert "Cellin" in s["zones_visited"]
    # destination avec tiret, autrefois tronquee en "rs_ext_cru"
    assert s["current_location"] == "rs_ext_cru-leo1"


def test_session_orison_fine_crash_downed(gamelog_state):
    """23/09 : amende 2000, Sabre Raven EX puis F8C detruit au pad (~1 m/s),
    secours en route, serie Orison Relief en cours."""
    s, ev = _replay(gamelog_state, "2026-09-23")
    assert [f["amount"] for f in _names(ev, "fined")] == [2000]
    assert s["fines_total"] == 2000
    assert [e["name"] for e in _names(ev, "ship_entered")] == [
        "Aegis Sabre Raven EX", "Anvil F8C Lightning"]
    destroyed = _names(ev, "ship_destroyed")
    assert len(destroyed) == 1 and destroyed[0]["speed"] == 1
    assert destroyed[0]["zone"] == "rs_ext_cru-leo1"
    assert s["downed"] == 1
    assert s["jurisdiction"] == "Crusader Industries"
    assert s["active_contracts"] == ["Orison Relief: Strike Nine Tails Squad"]
    assert s["current_objective"] == "Neutralize Anvil Valkyrie"
    ctx = gamelog_state.get_state_context()
    assert "objectif: Neutralize Anvil Valkyrie" in ctx
    assert "vaisseau: Anvil F8C Lightning" in ctx


def test_other_players_ships_never_become_current_ship(gamelog_state):
    """Les lignes 'Local Route Guard' (vaisseaux des autres joueurs, ex. 194
    RSI_Meteor le 23/09) ne doivent jamais definir current_ship."""
    gw_ = gamelog_state
    for line in SAMPLE:
        if "Local Route Guard" in line:
            m = gw_._RE_LINE.match(line)
            gw_._process_line(m.group("msg"), m.group("ts"))
    assert gw_._state["current_ship"] is None


def test_missions_not_inflated_by_tags(gamelog_state):
    """Ancienne regex : 'Action: StartFade' + tag [Missions] comptaient comme
    des missions (713 correspondances pour 24 contrats sur le vrai log)."""
    gw_ = gamelog_state
    gw_._process_line(
        '<UpdateNotificationItem> Notification "Contract Accepted:  A Call to Arms: " [7], '
        'Action: StartFade [Team_CoreGameplayFeatures][Missions][Comms]', "t")
    gw_._process_line(
        '<CMissionLogEntry::UpdateActiveObjective> start mission objective '
        '[Team_MissionFeatures][Missions]', "t")
    assert gw_._state["missions_started"] == 0


# ── Cas synthetiques (formes de lignes reelles) ───────────────────────────────

_NOTIF = ('<SHUDEvent_OnNotification> Added notification "{}: " [3] to queue. New queue size: 1, '
          'MissionId: [{}], ObjectiveId: [] [Team_CoreGameplayFeatures][Missions][Comms]')
_NO_MISSION = "00000000-0000-0000-0000-000000000000"


def test_leaving_armistice_clears_zone_and_echo_is_ignored(gamelog_state):
    gw_ = gamelog_state
    gw_._process_line(_NOTIF.format("Entering Armistice Zone - Combat Prohibited", _NO_MISSION), "t")
    assert gw_._state["zone_type"] == "Armistice Zone"
    gw_._process_line(_NOTIF.format("Leaving Armistice Zone - Caution Advised", _NO_MISSION), "t")
    assert gw_._state["zone_type"] is None
    # echo tardif de la notification d'entree : ne doit pas re-entrer en zone
    gw_._process_line('<UpdateNotificationItem> Notification "Entering Armistice Zone - '
                      'Combat Prohibited: " [2], Action: Remove', "t")
    assert gw_._state["zone_type"] is None


def test_jurisdiction_leaves_ungoverned(gamelog_state):
    gw_ = gamelog_state
    gw_._process_line(_NOTIF.format("Entered Ungoverned Jurisdiction", _NO_MISSION), "t")
    assert gw_._state["zone_type"] == "Ungoverned Jurisdiction"
    gw_._process_line(_NOTIF.format("Entered Rough & Ready Jurisdiction", _NO_MISSION), "t")
    assert gw_._state["zone_type"] is None
    assert gw_._state["jurisdiction"] == "Rough & Ready"


def test_contract_abandoned_via_player_left(gamelog_state):
    gw_ = gamelog_state
    mid = "80fb8214-2f26-458c-b499-839bb2428e16"
    gw_._process_line(_NOTIF.format("Contract Accepted:  Deep space hit", mid), "t")
    gw_._process_line(_NOTIF.format("Contract Accepted:  Deep space hit", mid), "t")  # re-acceptation
    assert gw_._state["missions_started"] == 1
    gw_._process_line(_NOTIF.format("New Objective: Clear Asteroid Base", mid), "t")
    gw_._process_line(f"<PlayerLeft> Received PlayerLeft push message for: mission_id {mid} "
                      "- player_id 100000000001 [Team_GameServices][Missions]", "t")
    assert gw_._state["active_contracts"] == []
    assert gw_._state["missions_abandoned"] == 1
    assert gw_._state["current_objective"] is None


def test_fatal_collision_other_vehicle_ignored(gamelog_state):
    gw_ = gamelog_state
    gw_._process_line(
        "<Failed to get starmap route data!> [ItemNavigation][CL][24564] | NOT AUTH | "
        "ANVL_Lightning_F8C_842925654391[842925654391]|CSCItemNavigation::"
        "GetStarmapRouteSegmentData|No Route loaded! [Team_CGP4][QuantumTravel]", "t")
    assert gw_._state["current_ship"] == "ANVL_Lightning_F8C"
    gw_._process_line(
        "<FatalCollision> Fatal Collision occured for vehicle ANVL_Lightning_F8C_111111111111 "
        "[Part: body, Pos: x: 1.0, y: 2.0, z: 3.0, Zone: pyro2, PlayerPilot: 1] after hitting "
        "entity: UNKNOWN. Relative Vel: x: 3.0, y: 4.0, z: 0.0, Collider [Id: -1]", "t")
    assert gw_._state["ships_destroyed"] == 0     # autre F8C, pas le notre
    gw_._process_line(
        "<FatalCollision> Fatal Collision occured for vehicle ANVL_Lightning_F8C_842925654391 "
        "[Part: body, Pos: x: 1.0, y: 2.0, z: 3.0, Zone: pyro2, PlayerPilot: 1] after hitting "
        "entity: UNKNOWN. Relative Vel: x: 3.0, y: 4.0, z: 0.0, Collider [Id: -1]", "t")
    assert gw_._state["ships_destroyed"] == 1
    assert gw_._state["last_ship_destroyed"]["speed"] == 5


def test_ship_change_clears_stale_class(gamelog_state):
    """Nouveau vaisseau : l'ancienne forme classe ne doit pas faire rejeter
    nos propres arrivees QT (filtre par vaisseau)."""
    gw_ = gamelog_state
    gw_._state["current_ship"] = "DRAK_Golem"
    gw_._process_line('<SHUDEvent_OnNotification> Added notification "You have joined channel '
                      "'Anvil F8C Lightning : Pilote'.", "t")
    assert gw_._state["current_ship"] is None
    assert gw_._state["ship_display_name"] == "Anvil F8C Lightning"
    assert gw_._state["in_ship"] is True
    gw_._process_line('<SHUDEvent_OnNotification> Added notification "You have left the channel '
                      "'Anvil F8C Lightning : Pilote'.", "t")
    assert gw_._state["in_ship"] is False


def test_clear_driver_exits_ship_immediately(gamelog_state):
    """Sortie instantanée du siège pilote via ClearDriver."""
    gw_ = gamelog_state
    events = []
    gw._callback = lambda ev, d: events.append((ev, d))
    gw_._state["in_ship"] = True
    gw_._process_line(
        "<Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node [100000000002] "
        "releasing control token for 'AEGS_Sabre_Raven_EX_847309770027' [847309770027] [Team_CGP4][Vehicle]",
        "2026-09-26T12:08:27.070Z"
    )
    assert gw_._state["in_ship"] is False
    assert len(events) == 1
    assert events[0][0] == "seat_exited"
    assert events[0][1]["ship"] == "AEGS_Sabre_Raven_EX_847309770027"


def test_prime_from_existing_tracks_in_ship(tmp_path):
    log_file = tmp_path / "Game.log"
    log_file.write_text(
        '<2026-09-26T12:00:00.000Z> [Notice] nickname="Pilote" playerGEID=100000000002\n'
        '<2026-09-26T12:04:01.758Z> [Notice] <Failed to get starmap route data!> [ItemNavigation][CL][61108] | NOT AUTH | AEGS_Sabre_Raven_EX_847309770027[847309770027]|CSCItemNavigation::GetStarmapRouteSegmentData|No Route loaded!\n'
        "<2026-09-26T12:08:27.070Z> [Notice] <Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node [100000000002] releasing control token for 'AEGS_Sabre_Raven_EX_847309770027' [847309770027] [Team_CGP4][Vehicle]\n",
        encoding="utf-8"
    )
    gw._prime_from_existing(str(log_file))
    state = gw.get_player_state()
    assert state["player_name"] == "Pilote"
    assert state["in_ship"] is False


@pytest.mark.parametrize("line,dest", [
    ("Player has selected point rs_ext_cru-leo1 as their destination", "rs_ext_cru-leo1"),
    ("Player has selected point rs_ext_nyx-castra_jp1 as their destination", "rs_ext_nyx-castra_jp1"),
])
def test_qt_dest_keeps_hyphens(line, dest):
    assert gw._RE_QT_DEST.search(line).group("dest") == dest


def test_selection_does_not_start_quantum(gamelog_state):
    """Une selection de cible n'est pas un saut (22 selections / 17 arrivees) :
    in_quantum couperait les alertes SCM du HUD."""
    gw_ = gamelog_state
    gw_._process_line(
        "<Player Selected Quantum Target - Local> [ItemNavigation][CL][45092] | NOT AUTH | "
        "DRAK_Golem_9552133375371[9552133375371]|CSCItemNavigation::OnPlayerSelectedQuantumTarget"
        "|Player has selected point OOC_Stanton_2b_Daymar as their destination, routing locally", "t")
    assert gw_._state["in_quantum"] is False
    assert gw_._state["qt_destination"] == "OOC_Stanton_2b_Daymar"
    assert gw_._state["current_ship"] == "DRAK_Golem"


def test_overlay_announcements():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ui.overlay import _gamelog_announcement as ann
    assert ann("injury", {"severity": "Minor", "part": "Left arm", "tier": 3}) == (
        "Blessure légère au bras gauche, soin niveau 3 requis.", "warning")
    assert ann("injury", {"severity": "Odd", "part": "Tail", "tier": 1}) == (
        "Blessure, soin niveau 1 requis.", "warning")
    assert ann("downed", {})[1] == "critical"
    assert ann("fined", {"amount": 2000}) == ("Amende de 2000 UEC.", "info")
    assert ann("ship_destroyed", {}) is None
