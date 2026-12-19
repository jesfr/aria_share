"""
Données de jeu extraites localement (game_data/*.json) — armes, boucliers,
groupes d'alimentation, refroidisseurs, moteurs quantiques, vaisseaux.
Vérifiées EN PREMIER par les tools search_item/search_vehicle (core/ai.py)
avant l'API externe star-citizen.wiki : zéro appel réseau, données issues
directement des fichiers du jeu (pas de latence de mise à jour du wiki).

Chargement paresseux + mis en cache par fichier (ships.json fait ~5 Mo,
chargé une seule fois par processus).
"""
import json
import logging
from pathlib import Path
from typing import Optional

_log = logging.getLogger("game_data")

_DATA_DIR = Path(__file__).parent.parent / "game_data"

_ITEM_FILES = {
    "weapon":       "weapons.json",
    "missile":      "missiles.json",
    "shield":       "shields.json",
    "powerplant":   "powerplants.json",
    "cooler":       "coolers.json",
    "quantumdrive": "quantumdrives.json",
}
_VEHICLE_FILE = "ships.json"

_CACHE: dict[str, list] = {}

_LABELS = {
    "max_shield_health":   "Santé bouclier max",
    "max_shield_regen":    "Régén bouclier max",
    "downed_regen_delay":  "Délai régén (bouclier à zéro)",
    "damaged_regen_delay": "Délai régén (endommagé)",
    "decay_ratio":         "Ratio de décroissance",
    "power_generation":    "Génération d'énergie",
    "power_consumption":   "Consommation d'énergie",
    "coolant_generation":  "Génération de refroidissement",
    "drive_speed_ms":      "Vitesse (m/s)",
    "engage_speed":        "Vitesse d'engagement (m/s)",
    "spool_up_time":       "Temps de montée en charge (s)",
    "cooldown_time":       "Temps de refroidissement (s)",
    "calibration_delay":   "Délai de calibration (s)",
    "jump_range":          "Portée de saut",
    "disconnect_range":    "Portée de déconnexion",
}


def _load(filename: str) -> list:
    if filename in _CACHE:
        return _CACHE[filename]
    path = _DATA_DIR / filename
    data: list = []
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            _log.warning(f"lecture {filename}: {e}")
    _CACHE[filename] = data
    return data


def _score(tokens: list[str], entry: dict) -> int:
    text = f"{entry.get('name','')} {entry.get('key','')}".lower()
    return sum(1 for t in tokens if t in text)


def search_item(query: str) -> Optional[dict]:
    """
    Cherche parmi armes/boucliers/groupes d'alimentation/refroidisseurs/
    moteurs quantiques locaux (toutes categories confondues, meilleur score
    global). Retourne l'entree avec une cle "_category" ajoutee, ou None.
    """
    tokens = [t for t in query.lower().split() if t]
    if not tokens:
        return None
    best: Optional[dict] = None
    best_score = 0
    for category, filename in _ITEM_FILES.items():
        for entry in _load(filename):
            s = _score(tokens, entry)
            if s > best_score:
                best_score = s
                best = {**entry, "_category": category}
    return best


def search_vehicle(query: str) -> Optional[dict]:
    """Cherche un vaisseau dans ships.json (nom/cle)."""
    tokens = [t for t in query.lower().split() if t]
    if not tokens:
        return None
    best: Optional[dict] = None
    best_score = 0
    for entry in _load(_VEHICLE_FILE):
        s = _score(tokens, entry)
        if s > best_score:
            best_score = s
            best = entry
    if best is None:
        return None
    return {**best, "_category": "ship"}


def _format_simple(e: dict, fields: list) -> str:
    lines = [f"Nom: {e.get('name','?')}", f"Fabricant: {e.get('manufacturer') or '?'}"]
    bits = []
    if e.get("size") is not None:
        bits.append(f"Taille {e['size']}")
    if e.get("grade") is not None:
        bits.append(f"Grade {e['grade']}")
    if e.get("class"):
        bits.append(f"Classe {e['class']}")
    if bits:
        lines.append("  ".join(bits))
    for f in fields:
        v = e.get(f)
        if v is not None:
            lines.append(f"{_LABELS.get(f, f)}: {v}")
    return "\n".join(lines)


def _format_weapon(e: dict) -> str:
    lines = [
        f"Nom: {e.get('name','?')}", f"Fabricant: {e.get('manufacturer') or '?'}",
        f"Type: {e.get('type','?')} ({e.get('subtype','?')})  Taille: {e.get('size','?')}",
    ]
    for fm in e.get("fire_modes", []) or []:
        lines.append(
            f"Mode {fm.get('mode_name','?')}: {fm.get('fire_rate_rpm','?')} coups/min, "
            f"dégâts/tir {fm.get('damage_per_shot','?')}, DPS {fm.get('dps','?')}, "
            f"portée {fm.get('range_m','?')} m, vitesse projectile {fm.get('projectile_speed','?')} m/s"
        )
    cap = e.get("capacitor") or {}
    if cap.get("max_ammo_load"):
        lines.append(f"Munitions max: {cap['max_ammo_load']}")
    return "\n".join(lines)


def _num(v, digits: int = 1):
    """Arrondit un float pour l'affichage (le DCB source a des imprecisions
    binaires du type 0.800000011920929) — '?' si absent."""
    if v is None:
        return "?"
    if not isinstance(v, float):
        return v
    return int(round(v)) if digits == 0 else round(v, digits)


def _format_missile(e: dict) -> str:
    lines = [
        f"Nom: {e.get('name','?')}", f"Fabricant: {e.get('manufacturer') or '?'}",
        f"Taille: {e.get('size','?')}  Grade: {e.get('grade','?')}",
        f"Dégâts: {_num(e.get('damage_total'), 0)}  Vitesse: {_num(e.get('speed'), 0)} m/s  "
        f"Durée de vie: {_num(e.get('max_lifetime_s'))} s",
    ]
    if e.get("allow_dumb_firing") or e.get("is_dumbfire"):
        lines.append("Tir sans verrouillage possible" if e.get("allow_dumb_firing")
                     else "Tir sans guidage uniquement")
    if e.get("lock_range_max_m") is not None:
        lines.append(
            f"Verrouillage: {_num(e.get('lock_range_min_m'), 0)}-{_num(e.get('lock_range_max_m'), 0)} m, "
            f"{_num(e.get('lock_time_s'))} s, angle {_num(e.get('locking_angle_deg'), 0)}°, "
            f"type {e.get('tracking_signal_type','?')}"
        )
    return "\n".join(lines)


def _format_ship(e: dict) -> str:
    lines = [
        f"Nom: {e.get('name','?')}", f"Fabricant: {e.get('manufacturer') or '?'}",
        f"Taille: {e.get('size','?')}  Équipage: {e.get('crew_size','?')}  "
        f"Classe: {e.get('movement_class','?')}",
    ]
    equipped = [it for it in (e.get("loadout") or []) if it.get("item")]
    if equipped:
        lines.append("Équipement principal :")
        for it in equipped[:15]:
            lines.append(f"  {it.get('port','?')}: {it['item']}")
    return "\n".join(lines)


def format_result(entry: dict) -> str:
    """Formate une entree renvoyee par search_item()/search_vehicle()."""
    category = entry.get("_category")
    if category == "weapon":
        return _format_weapon(entry)
    if category == "missile":
        return _format_missile(entry)
    if category == "shield":
        return _format_simple(entry, ["max_shield_health", "max_shield_regen",
                                      "downed_regen_delay", "damaged_regen_delay",
                                      "decay_ratio"])
    if category == "powerplant":
        return _format_simple(entry, ["power_generation", "power_consumption"])
    if category == "cooler":
        return _format_simple(entry, ["coolant_generation", "power_consumption"])
    if category == "quantumdrive":
        return _format_simple(entry, ["drive_speed_ms", "engage_speed", "spool_up_time",
                                      "cooldown_time", "calibration_delay",
                                      "jump_range", "disconnect_range"])
    if category == "ship":
        return _format_ship(entry)
    return entry.get("name", "?")
