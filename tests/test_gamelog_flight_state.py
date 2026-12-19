"""
Session AG — in_quantum : etat continu derive des bornes QT deja existantes
(depart via _RE_QT_ROUTE, arrivee via _RE_QT_ARRIVED), avec filtrage par
vaisseau sur l'arrivee (une ligne "Quantum Drive Arrived" peut concerner un
AUTRE vaisseau visible en reseau -- meme forme de message que "Local Route
Guard - Server Rerouted", confirme sur un vrai Game.log ou plusieurs
vaisseaux tiers apparaissent).
"""
import time

import core.gamelog_watcher as gw

_ROUTE = "Projected Start Location is PYR2 L4 for route to destination pyro2"
_ARRIVED_MY_SHIP = (
    "<Quantum Drive Arrived - Arrived at Final Destination> [ItemNavigation][CL][1] "
    "| NOT AUTH | ANVL_Lightning_F8C_722574403729[722574403729]"
    "|CSCItemNavigation::OnQuantumDriveArrived|Quantum Drive has arrived at final destination"
)
_ARRIVED_OTHER_SHIP = (
    "<Quantum Drive Arrived - Arrived at Final Destination> [ItemNavigation][CL][1] "
    "| NOT AUTH | ORIG_m80_723354938893[723354938893]"
    "|CSCItemNavigation::OnQuantumDriveArrived|Quantum Drive has arrived at final destination"
)


def test_route_sets_in_quantum_true(gamelog_state):
    gw_ = gamelog_state
    gw_._process_line(_ROUTE, "t")
    assert gw_._state["in_quantum"] is True


def test_own_arrival_clears_in_quantum_and_counts_jump(gamelog_state):
    gw_ = gamelog_state
    gw_._process_line(_ROUTE, "t")
    gw_._state["current_ship"] = "ANVL_Lightning_F8C"   # forme extraite par _RE_SHIP (sans ID instance)
    gw_._process_line(_ARRIVED_MY_SHIP, "t")
    assert gw_._state["in_quantum"] is False
    assert gw_._state["quantum_jumps"] == 1


def test_other_ship_arrival_does_not_clear_in_quantum_or_count(gamelog_state):
    gw_ = gamelog_state
    gw_._process_line(_ROUTE, "t")
    gw_._state["current_ship"] = "ANVL_Lightning_F8C"   # forme extraite par _RE_SHIP (sans ID instance)
    gw_._process_line(_ARRIVED_OTHER_SHIP, "t")
    assert gw_._state["in_quantum"] is True     # toujours en saut, ce n'est pas notre arrivee
    assert gw_._state["quantum_jumps"] == 0


def test_arrival_without_known_ship_accepted(gamelog_state):
    """current_ship encore inconnu -> on ne peut pas filtrer, on accepte (comportement prealable)."""
    gw_ = gamelog_state
    gw_._process_line(_ROUTE, "t")
    gw_._state["current_ship"] = None
    gw_._process_line(_ARRIVED_MY_SHIP, "t")
    assert gw_._state["in_quantum"] is False
    assert gw_._state["quantum_jumps"] == 1


def test_reset_session_clears_in_quantum(gamelog_state):
    gw_ = gamelog_state
    gw_._process_line(_ROUTE, "t")
    assert gw_._state["in_quantum"] is True
    gw_._reset_session()
    assert gw_._state["in_quantum"] is False


def test_quantum_timeout_safety_net(gamelog_state, monkeypatch):
    """Aucune ligne d'annulation connue -- filet de securite : au-dela du
    timeout sans arrivee, get_player_state() force in_quantum a False."""
    gw_ = gamelog_state
    gw_._process_line(_ROUTE, "t")
    assert gw_.get_player_state()["in_quantum"] is True

    monkeypatch.setattr(gw_, "_quantum_started_ts", time.time() - gw_._QUANTUM_TIMEOUT_S - 1)
    s = gw_.get_player_state()
    assert s["in_quantum"] is False
    assert gw_._state["in_quantum"] is False   # aussi corrige dans l'etat reel


def test_quantum_not_yet_timed_out_stays_true(gamelog_state, monkeypatch):
    gw_ = gamelog_state
    gw_._process_line(_ROUTE, "t")
    monkeypatch.setattr(gw_, "_quantum_started_ts", time.time() - 5)
    assert gw_.get_player_state()["in_quantum"] is True
