"""
Profil pilote structuré — remplace memory.md pour les données personnelles.
Fichier : profile.json à la racine du projet.
"""
import json
from datetime import date
from pathlib import Path

_PROFILE_FILE = Path(__file__).parent.parent / "profile.json"

_DEFAULTS: dict = {
    "main_ship": "",
    "ships_owned": [],
    "home_base": "",
    "goals": [],
    "preferences": [],
    "notes": [],
}


def load() -> dict:
    if _PROFILE_FILE.exists():
        try:
            data = json.loads(_PROFILE_FILE.read_text(encoding="utf-8"))
            return {**_DEFAULTS, **data}
        except Exception:
            pass
    return dict(_DEFAULTS)


def save(profile: dict):
    _PROFILE_FILE.write_text(
        json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def update_field(field: str, value) -> str:
    """
    Met à jour un champ structuré du profil.
    - Champs scalaires (main_ship, home_base) : remplace la valeur.
    - Champs liste (ships_owned, goals, preferences) : ajoute si absent.
    Retourne un message de confirmation.
    """
    profile = load()
    scalar_fields = {"main_ship", "home_base"}
    list_fields   = {"ships_owned", "goals", "preferences"}

    if field in scalar_fields:
        profile[field] = value
        save(profile)
        return f"Profil mis à jour : {field} = {value}"

    if field in list_fields:
        lst = profile.setdefault(field, [])
        if value not in lst:
            lst.append(value)
            save(profile)
            return f"Ajouté à {field} : {value}"
        return f"Déjà présent dans {field} : {value}"

    return f"Champ inconnu : {field}. Champs valides : main_ship, home_base, ships_owned, goals, preferences."


def add_note(fact: str) -> str:
    """Ajoute un fait libre horodaté dans notes[]."""
    profile = load()
    dated = f"[{date.today()}] {fact}"
    profile.setdefault("notes", []).append(dated)
    save(profile)
    return f"Note ajoutée : {dated}"


def build_context() -> str:
    """
    Construit un bloc texte compact (< 60 tokens) pour le system prompt.
    Retourne "" si le profil est entièrement vide.
    """
    p = load()
    parts = []

    if p.get("main_ship"):
        parts.append(f"vaisseau: {p['main_ship']}")
    if p.get("ships_owned"):
        parts.append(f"flotte: {', '.join(p['ships_owned'])}")
    if p.get("home_base"):
        parts.append(f"base: {p['home_base']}")
    if p.get("goals"):
        parts.append(f"objectifs: {'; '.join(p['goals'])}")
    if p.get("preferences"):
        parts.append(f"préférences: {'; '.join(p['preferences'])}")

    # Notes : 3 dernières seulement pour rester court
    notes = p.get("notes", [])
    if notes:
        parts.append(f"notes: {' | '.join(notes[-3:])}")

    return ("[Profil pilote] " + " | ".join(parts)) if parts else ""
