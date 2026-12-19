"""Transforme une trame protobuf en dictionnaire Python simple.

Règle : une donnée absente vaut `None` (jamais 0). Les ratios 0-1 du jeu
deviennent des pourcentages 0-100.
"""
import time

_GAME_STATES = {1: "menu", 2: "loading", 3: "in_game"}
_MASTER_MODES = {1: "nav", 2: "scm", 3: "stealth"}
_QD_STATES = {1: "off", 2: "idle", 3: "aligning", 4: "traveling", 5: "cooldown"}
_LOCOMOTION = {1: "on_foot", 2: "eva", 3: "seated"}
_DECOY, _NOISE = 1, 2
_ALERT_STATES = (3, 4, 5, 6)  # annunciateur : minor/major, fixe ou clignotant

# Ordre des faces fixé par le protocole ; la longueur dépend du vaisseau.
_FACE_NAMES = {1: ("bulle",), 2: ("avant", "arrière"),
               4: ("avant", "arrière", "gauche", "droit")}


def _pct(ratio) -> float:
    return round(max(0.0, min(1.0, float(ratio))) * 100.0, 1)


def _gauge_pct(gauge):
    if gauge.max <= 0:
        return None
    return _pct(gauge.current / gauge.max)


def _vehicle(state) -> dict:
    v = {"name": state.name or state.class_name, "class_name": state.class_name,
         "shields": None, "shields_powered": None, "hull": None, "h2": None, "qt": None,
         "speed": None, "altitude": None, "radar_altitude": None, "instruments": False, "master": None, "qd": None, "missile": False, "hit": False}
    if state.HasField("power"):
        v["shields_powered"] = state.power.shield_generators
    if state.HasField("shields"):
        faces = list(state.shields.faces)
        names = _FACE_NAMES.get(len(faces), ())
        v["shields"] = {"level": _pct(state.shields.level),
                        "faces": {n: _pct(f) for n, f in zip(names, faces)}}
    if state.HasField("health"):
        v["hull"] = _pct(state.health)
    if state.HasField("flight") and state.flight.HasField("instruments"):
        inst = state.flight.instruments
        v["h2"] = _pct(inst.hydrogen_fuel)
        if inst.HasField("quantum_fuel"):
            v["qt"] = _pct(inst.quantum_fuel)
        v["speed"] = round(inst.speed, 1)
        v["instruments"] = True
        # Altitude mer : seulement près d'une planète
        if inst.HasField("altitude"):
            v["altitude"] = round(inst.altitude)
            v["radar_altitude"] = round(inst.radar_altitude)
    if state.HasField("master_mode"):
        # Valeur 0 dans un message présent : mode non listé (ex. SMP)
        v["master"] = _MASTER_MODES.get(state.master_mode.mode)
    if state.HasField("quantum_travel"):
        qt = state.quantum_travel
        v["qd"] = {
            "state": _QD_STATES.get(qt.state),
            "destination": qt.destination.display_name if qt.HasField("destination") else None,
            "eta_s": qt.eta_seconds if qt.HasField("eta_seconds") else None,
            "distance_m": qt.remaining_distance_m if qt.HasField("remaining_distance_m") else None,
        }
    if state.HasField("annunciators"):
        v["missile"] = state.annunciators.misl in _ALERT_STATES
        v["hit"] = state.annunciators.hit in _ALERT_STATES
    return v


def _weapons(frame) -> dict:
    """Charges restantes, additionnées par type (un lanceur = une entrée)."""
    totals = {_DECOY: 0, _NOISE: 0}
    seen = set()
    for cm in frame.countermeasures:
        if cm.type in totals:
            totals[cm.type] += int(cm.amount)
            seen.add(cm.type)
    return {"decoy": totals[_DECOY] if _DECOY in seen else None,
            "noise": totals[_NOISE] if _NOISE in seen else None}


def _actor(actor, contracts: dict) -> dict:
    a = {"locomotion": None, "health": None, "oxygen": None, "location": None,
         "jurisdiction": None, "armistice": None, "crime_stat": None, "contract": None}
    if actor.HasField("vitals"):
        if actor.vitals.HasField("health"):
            a["health"] = _gauge_pct(actor.vitals.health)
        if actor.vitals.HasField("oxygen"):
            a["oxygen"] = _gauge_pct(actor.vitals.oxygen)
    if not actor.HasField("state"):
        return a
    st = actor.state
    a["locomotion"] = _LOCOMOTION.get(st.locomotion)
    a["crime_stat"] = st.crime_stat
    if st.HasField("location"):
        loc = st.location
        if loc.hierarchy:
            a["location"] = " / ".join(x.display_name for x in loc.hierarchy if x.display_name) or None
        if loc.HasField("jurisdiction"):
            a["jurisdiction"] = loc.jurisdiction.display_name
        a["armistice"] = loc.armistice_zone
    if st.HasField("tracked_contract"):
        c = st.tracked_contract
        # Le détail n'est envoyé qu'au changement de révision : on le garde.
        if c.HasField("details"):
            d = c.details
            contracts.clear()
            contracts[c.revision] = {
                "title": d.title,
                "objective": d.current_objective.text if d.HasField("current_objective") else None,
                "done": d.objectives_completed,
                "total": d.objectives_total,
            }
        a["contract"] = contracts.get(c.revision)
    return a


def build(frame, contracts: dict) -> dict:
    """`contracts` est un cache appartenant à l'appelant (détail de contrat)."""
    snap = {"ts": time.time(), "game_state": None, "menu_open": False,
            "vehicle": None, "weapons": None, "actor": None}
    if frame.HasField("game"):
        snap["game_state"] = _GAME_STATES.get(frame.game.state)
        snap["menu_open"] = frame.game.menu_open
    if frame.HasField("vehicle") and frame.vehicle.HasField("state"):
        snap["vehicle"] = _vehicle(frame.vehicle.state)
    if frame.HasField("weapons"):
        snap["weapons"] = _weapons(frame.weapons)
    if frame.HasField("actor"):
        snap["actor"] = _actor(frame.actor, contracts)
    return snap


def flight_mode(snap: dict) -> str:
    """sol | nav | scm | furtif | quantum | vaisseau | inconnu"""
    if not snap or snap.get("game_state") != "in_game":
        return "inconnu"
    vehicle = snap.get("vehicle")
    if vehicle:
        qd = vehicle.get("qd")
        if qd and qd.get("state") == "traveling":
            return "quantum"
        return {"nav": "nav", "scm": "scm", "stealth": "furtif"}.get(vehicle.get("master"), "vaisseau")
    actor = snap.get("actor")
    if actor and actor.get("locomotion") in ("on_foot", "eva"):
        return "sol"
    return "inconnu"
