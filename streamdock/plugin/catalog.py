"""Ce que chaque touche peut afficher, et l'action de jeu qu'elle déclenche par défaut.

Les lecteurs travaillent sur la trame protobuf brute : `None` = donnée absente.
"""

# --- accès aux sous-messages -------------------------------------------------

def _sub(msg, *path):
    for name in path:
        if msg is None or not msg.HasField(name):
            return None
        msg = getattr(msg, name)
    return msg


def vehicle(f):
    return _sub(f, "vehicle", "state")


def _actor(f):
    return _sub(f, "actor", "state")


# --- bascules d'état ---------------------------------------------------------

_DEPLOY = {1: "off", 2: "deploying", 3: "on", 4: "retracting"}


def _deploy(field):
    def read(f):
        st = _sub(f, "vehicle", "state", "flight", "state")
        return _DEPLOY.get(getattr(st, field)) if st is not None and st.HasField(field) else None
    return read


def _flag(value):
    return None if value is None else ("on" if value else "off")


def _power(field):
    def read(f):
        p = _sub(f, "vehicle", "state", "power")
        return None if p is None else _flag(getattr(p, field))
    return read


def _ifcs(field):
    def read(f):
        a = _sub(f, "vehicle", "state", "flight", "settings", field)
        return None if a is None else _flag(a.enabled)
    return read


def _weapon(field, invert=False):
    def read(f):
        s = _sub(f, "weapons", "settings")
        return None if s is None else _flag(getattr(s, field) != invert)
    return read


def _lights(f):
    v = vehicle(f)
    return None if v is None else _flag(v.lights_enabled)


def _doors(field, on_value):
    def read(f):
        d = _sub(f, "vehicle", "state", "doors")
        value = getattr(d, field) if d is not None else 0
        return None if not value else _flag(value == on_value)
    return read


def _light_amp(f):
    s = _sub(f, "vehicle", "state", "flight", "settings")
    return None if s is None else _flag(s.flight_light_amplification)


# id (= nom des icônes) : (libellé, lecteur, action par défaut)
STATES = {
    "gear": ("Train d'atterrissage", _deploy("gear"), "v_toggle_landing_system"),
    "vtol": ("VTOL", _deploy("vtol"), "v_vtol_toggle"),
    "transformation": ("Transformation", _deploy("transformation"), "v_transform_cycle"),
    "lights": ("Lumières", _lights, "v_lights"),
    "doors_open": ("Portes", _doors("open_state", 1), "v_toggle_all_doors"),
    "doors_lock": ("Verrouillage des portes", _doors("lock_state", 2), "v_toggle_all_doorlocks"),
    "pwr_all": ("Alimentation", _power("powerplants"), "v_power_toggle"),
    "pwr_engines": ("Moteurs", _power("engines"), "v_power_toggle_thrusters"),
    "pwr_shields": ("Boucliers (alimentation)", _power("shield_generators"), "v_power_toggle_shields"),
    "pwr_weapons": ("Armes (alimentation)", _power("weapons"), "v_power_toggle_weapons"),
    "ifcs_coupled": ("Couplé / découplé", _ifcs("ifcs_coupled"), "v_ifcs_vector_decoupling_toggle"),
    "ifcs_cruise": ("Mode croisière", _ifcs("ifcs_cruise_mode"), "v_ifcs_throttle_swap_mode"),
    "ifcs_g_safe": ("G-Safe", _ifcs("ifcs_g_safe"), "v_ifcs_toggle_gforce_safety"),
    "ifcs_esp": ("ESP", _ifcs("ifcs_esp"), "v_ifcs_toggle_esp"),
    "ifcs_speed_limiter": ("Limiteur de vitesse", _ifcs("ifcs_speed_limiter"), "v_ifcs_speed_limiter_toggle"),
    "ifcs_gravity_comp": ("Compensation gravité", _ifcs("ifcs_gravity_compensation"), "v_ifcs_gravity_compensation_toggle"),
    "ifcs_wind_comp": ("Compensation vent", _ifcs("ifcs_wind_compensation"), "v_ifcs_wind_compensation_toggle"),
    "ifcs_prox_assist": ("Aide de proximité", _ifcs("ifcs_proximity_assist"), "v_ifcs_proximity_assist_toggle"),
    "ifcs_stability": ("Stabilité", _ifcs("ifcs_stability"), "v_ifcs_stability_toggle"),
    "ifcs_core": ("IFCS", _ifcs("ifcs_core"), "v_ifcs_core_toggle"),
    "ifcs_command_behaviour": ("Comportement des commandes", _ifcs("ifcs_command_behaviour"), "v_ifcs_command_toggle"),
    "light_amp": ("Vision nocturne", _light_amp, "v_light_amplification_toggle"),
    "wpn_gimbal": ("Gimbals", _weapon("gimbals_locked", invert=True), "v_weapon_gimbals_state_toggle"),
    "wpn_stagger": ("Tir alterné", _weapon("staggered_fire"), "v_weapon_staggered_fire_toggle"),
    "wpn_lag_pip": ("Pip lead / lag", _weapon("use_lag_pips"), "v_weapon_pip_toggle_lead_lag"),
    "wpn_single_pip": ("Pip unique", _weapon("use_single_pips"), "v_weapon_pip_combination_type_toggle"),
    "wpn_pip_fade": ("Pips estompés", _weapon("use_fading_pips"), "v_weapon_pip_fade_toggle"),
    "wpn_prec_lines": ("Lignes de précision", _weapon("precision_lines"), "v_weapon_pip_prec_line_toggle"),
    "wpn_magnified": ("Vue grossie des armes", _weapon("magnified_ui"), "v_weapon_ui_scale_toggle"),
}

# --- voyants -----------------------------------------------------------------

ANNUNCIATORS = {
    "shld": "Boucliers", "misl": "Missile", "hit": "Touché", "pwr": "Alimentation",
    "wpn": "Armes", "thr": "Moteurs", "cool": "Refroidissement", "qdrv": "Quantum",
    "radr": "Radar", "prox": "Proximité",
}
# état du jeu -> (image, clignote)
_ANN = {1: ("nominal_steady", False), 2: ("off_steady", False), 3: ("flash-minor", True),
        4: ("caution_steady", False), 5: ("flash-major", True), 6: ("warning_steady", False)}


def annunciator_image(f, name, blink_on):
    """Nom de fichier (sans dossier) du voyant."""
    a = _sub(f, "vehicle", "state", "annunciators")
    if a is None:
        return f"{name}_off_stale"
    suffix, blinks = _ANN.get(getattr(a, name), ("off_steady", False))
    if blinks:
        suffix += "_on" if blink_on else "_off"
    return f"{name}_{suffix}"


# --- jauges ------------------------------------------------------------------

FACE_NAMES = {1: ("bulle",), 2: ("avant", "arrière"), 4: ("avant", "arrière", "gauche", "droit")}
NONE = (None, None, None)     # (texte, %, niveau)


def _pct(ratio):
    return max(0.0, min(100.0, ratio * 100.0))


def level(pct):
    return "off" if pct is None else "crit" if pct <= 25 else "warn" if pct <= 50 else "ok"


def percent(value):
    return NONE if value is None else (f"{round(value)}%", value, level(value))


def plain(text):
    return NONE if text is None else (text, None, "ok")


def shield_faces(f):
    s = _sub(f, "vehicle", "state", "shields")
    if s is None:
        return {}
    faces = list(s.faces)
    return {n: _pct(v) for n, v in zip(FACE_NAMES.get(len(faces), ()), faces)}


def shields(f):
    s = _sub(f, "vehicle", "state", "shields")
    return percent(None if s is None else _pct(s.level))


def hull(f):
    v = vehicle(f)
    return percent(_pct(v.health) if v is not None and v.HasField("health") else None)


def _face(name):
    return lambda f: percent(shield_faces(f).get(name))


def instruments(f):
    return _sub(f, "vehicle", "state", "flight", "instruments")


def _fuel(field):
    def read(f):
        i = instruments(f)
        if i is None or (field == "quantum_fuel" and not i.HasField(field)):
            return NONE
        return percent(_pct(getattr(i, field)))
    return read


h2, qt = _fuel("hydrogen_fuel"), _fuel("quantum_fuel")


def distance(metres):
    return f"{metres / 1000:.1f} km" if abs(metres) >= 10000 else f"{round(metres)} m"


def speed(f):
    i = instruments(f)
    return plain(None if i is None else f"{round(i.speed)}")


def heading(f):
    i = instruments(f)
    return plain(None if i is None else f"{round(i.heading) % 360:03d}°")


def altitude(f):
    i = instruments(f)
    if i is None:
        return NONE
    return plain(distance(i.altitude) if i.HasField("altitude") else "ESPACE")


def radar_altitude(f):
    i = instruments(f)
    return plain(None if i is None else distance(i.radar_altitude))


def vertical_speed(f):
    i = instruments(f)
    return plain(None if i is None else f"{i.vertical_speed_indicator:+.0f}")


def atmosphere(f):
    i = instruments(f)
    return plain(None if i is None else f"{i.atmospheric_density:.2f}")


def gforce(f):
    i = instruments(f)
    if i is None or not i.HasField("g_meter") or i.g_meter.max <= 0:
        return NONE
    g = i.g_meter
    return (f"{g.current:.1f} G", _pct(abs(g.current) / g.max), "ok")


def _vital(field):
    def read(f):
        v = _sub(f, "actor", "vitals", field)
        return NONE if v is None or v.max <= 0 else percent(_pct(v.current / v.max))
    return read


def _vital_value(group, field, form):
    def read(f):
        v = _sub(f, "actor", group)
        return plain(None if v is None else form.format(getattr(v, field)))
    return read


def _body_temperature(f):
    v = _sub(f, "actor", "vitals", "body_temperature")
    return plain(None if v is None else f"{v.current:.1f}°")


def countermeasures(f, kind):
    w = _sub(f, "weapons")
    found = [c.amount for c in w.countermeasures if c.type == kind] if w is not None else []
    return sum(found) if found else None


def _countermeasure(kind, critical):
    def read(f):
        total = countermeasures(f, kind)
        return NONE if total is None else (str(total), None, "crit" if total <= critical else "ok")
    return read


decoys, noises = _countermeasure(1, 5), _countermeasure(2, 2)


def _balance_value(f):
    s = _actor(f)
    return plain(None if s is None else f"{s.uec_balance:,}".replace(",", " "))


# id : (libellé, texte court, lecteur, action par défaut)
GAUGES = {
    "shields": ("Boucliers", "BOUCLIERS", shields, ""),
    "shields_faces": ("Boucliers (par face)", "BOUCLIERS", shields, ""),
    "shield_front": ("Bouclier avant", "B. AVANT", _face("avant"), "v_shield_raise_level_forward"),
    "shield_back": ("Bouclier arrière", "B. ARRIÈRE", _face("arrière"), "v_shield_raise_level_back"),
    "shield_left": ("Bouclier gauche", "B. GAUCHE", _face("gauche"), "v_shield_raise_level_left"),
    "shield_right": ("Bouclier droit", "B. DROIT", _face("droit"), "v_shield_raise_level_right"),
    "hull": ("Coque", "COQUE", hull, ""),
    "h2": ("Carburant H2", "H2", h2, ""),
    "qt": ("Carburant quantique", "QUANTUM", qt, ""),
    "decoy": ("Leurres", "LEURRES", decoys, "v_weapon_countermeasure_decoy_launch"),
    "noise": ("Brouilleurs", "BRUIT", noises, "v_weapon_countermeasure_noise_launch"),
    "speed": ("Vitesse", "M/S", speed, ""),
    "gforce": ("Force G", "FORCE G", gforce, "v_ifcs_reset_gmeter_max"),
    "heading": ("Cap", "CAP", heading, ""),
    "altitude": ("Altitude (mer)", "ALTITUDE", altitude, ""),
    "radar_altitude": ("Altitude radar", "RADAR", radar_altitude, ""),
    "vertical_speed": ("Vitesse verticale", "VERT. M/S", vertical_speed, ""),
    "atmosphere": ("Densité atmosphère", "ATMO KG/M³", atmosphere, ""),
    "health": ("Santé", "SANTÉ", _vital("health"), ""),
    "oxygen": ("Oxygène", "OXYGÈNE", _vital("oxygen"), ""),
    "hunger": ("Faim", "FAIM", _vital("hunger"), ""),
    "thirst": ("Soif", "SOIF", _vital("thirst"), ""),
    "body_temperature": ("Température du corps", "TEMP. CORPS", _body_temperature, ""),
    "heart_rate": ("Rythme cardiaque", "BPM", _vital_value("vitals", "heart_rate", "{:.0f}"), ""),
    "gravity": ("Gravité", "GRAVITÉ G", _vital_value("vitals", "gravity", "{:.2f}"), ""),
    "pressure": ("Pression", "PRESSION atm", _vital_value("vitals", "pressure", "{:.2f}"), ""),
    "external_temperature": ("Température extérieure", "EXTÉRIEUR",
                             _vital_value("environment", "external_temperature", "{:.0f}°"), ""),
    "radiation": ("Radiations", "RADIATIONS",
                  _vital_value("environment", "ambient_radiation_rate", "{:.2f}"), ""),
    "balance": ("Solde aUEC", "aUEC", _balance_value, ""),
}

INSTRUMENTS = {"heading": "Cap", "speed": "Vitesse", "altitude": "Altitude (mer)",
               "radar_altitude": "Altitude radar", "vertical_speed": "Vitesse verticale",
               "atmosphere": "Densité atmosphère"}

# --- modes, quantum, pilote ---------------------------------------------------

MASTER = {1: ("NAV", "v_master_mode_set_nav"), 2: ("SCM", "v_master_mode_set_scm"), 3: ("SMP", None)}


def master_mode(f):
    """(nom, icône, en changement) ou None."""
    m = _sub(f, "vehicle", "state", "master_mode")
    if m is None or m.mode not in MASTER:
        return None
    name, icon = MASTER[m.mode]
    return name, icon, not m.spooled


OPERATOR = {1: ("INACTIF", None), 2: ("VOL", "v_set_flight_mode"), 3: ("COMBAT", "v_set_guns_mode"),
            4: ("TOURELLE", None), 5: ("MISSILES", None), 6: ("SCAN", "v_set_scan_mode"),
            7: ("MINAGE", "v_set_mining_mode"), 8: ("QUANTUM", "v_set_quantum_mode"),
            9: ("RAVITAIL.", "v_set_refuel_mode"), 11: ("RÉCUP.", "v_set_salvage_mode")}


def operator_mode(f):
    s = _actor(f)
    if s is None or not s.HasField("operator_mode"):
        return None
    return OPERATOR.get(s.operator_mode)


def quantum(f):
    """dict de l'état du saut, ou None sans moteur quantique."""
    q = _sub(f, "vehicle", "state", "quantum_travel")
    if q is None:
        return None
    eta = q.eta_seconds if q.HasField("eta_seconds") else None
    spool = round(q.spool_ratio * 100)
    phase, color, progress = {1: ("ÉTEINT", "dim", None), 2: ("PRÊT", "ok", None),
                              3: ("ALIGNEMENT", "warn", round(q.calibration_ratio * 100)),
                              4: ("EN SAUT", "blue", None),
                              5: ("REFROIDIT", "warn", None)}.get(q.state, ("—", "dim", None))
    if q.state == 2 and 0 < spool < 100:
        phase, color, progress = "MONTÉE", "warn", spool
    if q.state == 4 and eta is not None and eta <= 5:
        phase = "ARRIVÉE"
    return {"phase": phase, "color": color, "progress": progress, "eta": eta,
            "busy": q.state in (3, 4) or phase == "MONTÉE",
            "travel": q.state == 4,
            "destination": q.destination.display_name if q.HasField("destination") else "",
            "distance": q.remaining_distance_m if q.HasField("remaining_distance_m") else None}


def clock(seconds):
    s = max(0, int(seconds))
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def places(f):
    """Chaîne des lieux, du plus large au plus précis."""
    s = _actor(f)
    if s is None or not s.HasField("location"):
        return []
    return [x.display_name for x in s.location.hierarchy if x.display_name]


def law(f):
    """(juridiction, armistice) ou None."""
    s = _actor(f)
    if s is None or not s.HasField("location"):
        return None
    loc = s.location
    name = loc.jurisdiction.display_name if loc.HasField("jurisdiction") else ""
    return name, loc.armistice_zone


def pilot(f):
    """(nom, CrimeStat) ou None."""
    s = _actor(f)
    return None if s is None else (s.player_name, s.crime_stat)


ROLES = {1: "PILOTE", 2: "ARTILLEUR", 3: "ÉQUIPAGE"}
LOCOMOTION = {1: "À PIED", 2: "EN EVA", 3: "ASSIS"}


def seat(f):
    s = _actor(f)
    if s is None:
        return None
    return ROLES.get(s.crew_role, "—"), LOCOMOTION.get(s.locomotion, "—"), s.seat_name


# Un appui doit durer au moins 1,5 s pour ces actions
GUARDED = ("eject", "self_destruct", "emergency_exit", "jettison")
CONFIRM_S = 1.5
