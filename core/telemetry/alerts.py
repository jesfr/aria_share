"""Alertes à partir des valeurs exactes de la télémétrie.

Les valeurs du jeu sont fiables : pas de lissage ni de double lecture. Il reste
une hystérésis (une alerte ne se répète que si la valeur est remontée) et une
limite de débit.
"""
import time

WARNING = "warning"
CRITICAL = "critical"

DEFAULTS = {
    "shields_warn": 50, "shields_crit": 20,
    "hull_warn": 75, "hull_crit": 40,
    "h2_warn": 25, "h2_crit": 10,
    "qt_warn": 20, "qt_crit": 10,
    "decoy_warn": 5, "noise_warn": 2,
    "health_warn": 50, "oxygen_warn": 25,
    "missile": True,
}

PERCENT_KEYS = ("shields_warn", "shields_crit", "hull_warn", "hull_crit", "h2_warn",
                "h2_crit", "qt_warn", "qt_crit", "health_warn", "oxygen_warn")
COUNT_KEYS = ("decoy_warn", "noise_warn")

_REARM_PCT = 5
_CRITICAL_COOLDOWN_S = 8.0
_WARNINGS_PER_MINUTE = 4

_FACE_PHRASES = {"avant": "Bouclier avant", "arrière": "Bouclier arrière",
                 "gauche": "Bouclier gauche", "droit": "Bouclier droit",
                 "bulle": "Bouclier"}


def settings(raw: dict | None) -> dict:
    """Seuils complets : valeurs par défaut + valeurs valides de l'utilisateur."""
    out = dict(DEFAULTS)
    for key, value in (raw or {}).items():
        if key == "missile":
            if isinstance(value, bool):
                out[key] = value
        elif key in out and isinstance(value, (int, float)) and not isinstance(value, bool):
            top = 100 if key in PERCENT_KEYS else 500
            if 0 <= value <= top:
                out[key] = int(value)
    return out


def _conditions(snap: dict, cfg: dict) -> dict:
    """{clé: (zone, valeur, [(niveau, seuil, phrase, gravité)], est_un_compte)}.

    Les niveaux vont du moins grave au plus grave. 0 = alerte désactivée.
    """
    out = {}
    vehicle = snap.get("vehicle")
    if vehicle:
        shields = vehicle.get("shields")
        # En mode NAV ou en saut, les boucliers sont bas par conception ; coupés
        # aussi. Aucune alerte dans ces cas.
        if (shields and vehicle.get("master") != "nav"
                and vehicle.get("shields_powered") is not False
                and (vehicle.get("qd") or {}).get("state") != "traveling"):
            for face, value in shields["faces"].items():
                name = _FACE_PHRASES[face]
                zone = name if face != "bulle" else "Boucliers"
                out["shield:" + face] = (zone, value, [
                    (1, cfg["shields_warn"], f"{name} faible.", WARNING),
                    (2, cfg["shields_crit"], f"{name} critique !", CRITICAL)], False)
        if vehicle.get("hull") is not None:
            out["hull"] = ("Coque", vehicle["hull"], [
                (1, cfg["hull_warn"], "Coque endommagée.", WARNING),
                (2, cfg["hull_crit"], "Coque critique !", CRITICAL)], False)
        if vehicle.get("h2") is not None:
            out["h2"] = ("H2 Fuel", vehicle["h2"], [
                (1, cfg["h2_warn"], "Carburant hydrogène faible, pensez à ravitailler.", WARNING),
                (2, cfg["h2_crit"], "Carburant hydrogène critique !", CRITICAL)], False)
        if vehicle.get("qt") is not None:
            out["qt"] = ("Quantum Fuel", vehicle["qt"], [
                (1, cfg["qt_warn"], "Carburant quantique faible.", WARNING),
                (2, cfg["qt_crit"], "Carburant quantique critique !", CRITICAL)], False)
        weapons = snap.get("weapons")
        if weapons:
            for key, zone, low, empty, limit in (
                    ("decoy", "Decoy", "Leurres bientôt épuisés.", "Leurres épuisés !", cfg["decoy_warn"]),
                    ("noise", "Noise", "Brouillage bientôt épuisé.", "Brouillage épuisé !", cfg["noise_warn"])):
                if weapons.get(key) is not None and limit > 0:
                    out[key] = (zone, weapons[key], [(1, limit, low, WARNING),
                                                     (2, 0, empty, CRITICAL)], True)
    actor = snap.get("actor")
    if actor:
        if actor.get("health") is not None:
            out["health"] = ("Santé", actor["health"], [
                (1, cfg["health_warn"], "Santé critique !", CRITICAL)], False)
        if actor.get("oxygen") is not None:
            out["oxygen"] = ("Oxygène", actor["oxygen"], [
                (1, cfg["oxygen_warn"], "Oxygène faible !", CRITICAL)], False)
    return out


class AlertEngine:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._announced = {}       # clé -> niveau déjà annoncé
        self._last_spoken = {}     # clé -> horodatage
        self._warnings = []        # horodatages des avertissements
        self._vehicle = None
        self._missile = False
        self.active = {}           # zone -> gravité

    def evaluate(self, snap: dict, cfg: dict, now: float | None = None) -> list[dict]:
        """Retourne les alertes à annoncer pour cette trame."""
        now = time.time() if now is None else now
        if snap.get("game_state") != "in_game":
            self.active = {}
            return []

        vehicle = snap.get("vehicle")
        class_name = vehicle.get("class_name") if vehicle else None
        if class_name and class_name != self._vehicle:
            # Autre vaisseau : ses valeurs n'ont rien à voir avec l'ancien
            self._vehicle = class_name
            for key in [k for k in self._announced if k not in ("health", "oxygen")]:
                del self._announced[key]

        out = []
        active = {}

        missile = bool(vehicle and vehicle.get("missile") and cfg["missile"])
        if missile:
            active["Missile"] = CRITICAL
            if not self._missile and now - self._last_spoken.get("missile", 0) >= _CRITICAL_COOLDOWN_S:
                self._last_spoken["missile"] = now
                out.append({"zone": "Missile", "phrase": "Alerte missile !", "gravite": CRITICAL})
        self._missile = missile

        for key, (zone, value, levels, is_count) in _conditions(snap, cfg).items():
            if not is_count:   # seuil à 0 = niveau désactivé, hors hystérésis aussi
                levels = [lv for lv in levels if lv[1] > 0]
            limits = {lv[0]: lv[1] for lv in levels}
            top = max(limits.values(), default=0)
            margin = 0 if is_count else _REARM_PCT
            crossed = None
            for level, limit, phrase, gravite in levels:
                # Comptes : « au plus N » (0 = vide) ; pourcentages : « sous N »
                hit = value <= limit if is_count else value < limit
                if hit:
                    crossed = (level, phrase, gravite)
            done = self._announced.get(key, 0)
            if crossed is None:
                if done and (not limits or value > top + margin):
                    del self._announced[key]
                continue
            level, phrase, gravite = crossed
            active[zone] = gravite
            if level < done:
                # Remontée partielle : on redescend le niveau pour pouvoir
                # réannoncer le critique si la valeur replonge.
                if value > limits.get(done, top) + margin:
                    self._announced[key] = level
                continue
            if level == done:
                continue
            if gravite == CRITICAL:
                if now - self._last_spoken.get(key, 0) < _CRITICAL_COOLDOWN_S:
                    continue
            else:
                self._warnings = [t for t in self._warnings if now - t < 60]
                if len(self._warnings) >= _WARNINGS_PER_MINUTE:
                    continue
                self._warnings.append(now)
            self._announced[key] = level
            self._last_spoken[key] = now
            out.append({"zone": zone, "phrase": phrase, "gravite": gravite})

        self.active = active
        return out
