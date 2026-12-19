"""Réponses LOCALES aux questions sur le vaisseau et le personnage.

La licence du SDK interdit d'envoyer la télémétrie à une IA en ligne : ces
questions sont reconnues ici, par motifs, et la réponse ne passe par aucun
service. Tout ce qui n'est pas reconnu retourne None et suit le chemin normal.
"""
import re
import unicodedata

# Une demande d'information sur SON vaisseau. Sans un de ces marqueurs, la
# phrase est peut-être une commande (« boucliers avant ») : on ne l'intercepte pas.
_ASKING = re.compile(
    r"\b(etat|niveau|statut|rapport|situation|combien|reste|restant|restants|restantes|"
    r"mes|mon|ma|j ai|on a|je suis|sommes nous|suis je|quel|quelle|dans combien)\b|\?")

# Commandes, raccourcis et questions de catalogue : jamais pour nous.
_NOT_OURS = re.compile(
    r"\b(mets|met|mettre|active|activer|desactive|coupe|allume|eteins|baisse|monte|augmente|reduis|"
    r"ouvre|ferme|envoie|ajoute|note|transfere|redirige|raccourci|touche|comment (faire|on|je)|"
    r"prix|cout|coute|acheter|vendre|ou (trouver|acheter|vendre)|meilleur|route|"
    r"d un|d une|du \w+ (black|red|max))\b")


def normalize(text: str) -> str:
    plain = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in plain if unicodedata.category(c) != "Mn")
    plain = re.sub(r"[^a-z0-9?]+", " ", plain)
    return plain.strip()


_TOPICS = (
    ("report", r"\b(rapport|etat du vaisseau|situation du vaisseau|etat de mon vaisseau)\b"),
    ("shields", r"\bbouclier"),
    ("hull", r"\bcoque\b"),
    ("qt", r"\b(quantique|quantum fuel|carburant quantum)\b"),
    ("h2", r"\b(hydrogene|h2|carburant)\b"),
    ("decoy", r"\b(leurre|leurres|decoy|decoys)\b"),
    ("noise", r"\b(brouilleur|brouilleurs|brouillage|noise)\b"),
    ("cm", r"\bcontre mesure"),
    ("eta", r"\b(arrivee|on arrive|arrive t on|eta|destination|saut)\b"),
    ("mode", r"\b(mode de vol|quel mode|master mode|en scm|en nav)\b"),
    ("vitals", r"\b(ma sante|mon oxygene|ma vie|mes constantes)\b"),
    ("location", r"\b(ou suis je|ou sommes nous|ma position)\b"),
    ("contract", r"\b(mon contrat|ma mission|mon objectif|objectif en cours|mission en cours)\b"),
)

# Sujets que seul le jeu peut donner : sans télémétrie, on le dit au lieu de
# laisser l'IA inventer une valeur.
_SHIP_ONLY = {"report", "shields", "hull", "qt", "h2", "decoy", "noise", "cm"}


def topic_of(text: str) -> str | None:
    t = normalize(text)
    if not t or len(t.split()) > 12 or _NOT_OURS.search(t):
        return None
    for name, pattern in _TOPICS:
        if re.search(pattern, t):
            if name == "location" or _ASKING.search(t):
                return name
            return None
    return None


def _n(value) -> str:
    return f"{round(value)} pour cent"


def _shields(v) -> str | None:
    s = v.get("shields")
    if not s:
        return None
    faces = s["faces"]
    if len(faces) <= 1:
        return f"Boucliers à {_n(s['level'])}."
    detail = ", ".join(f"{face} {round(val)}" for face, val in faces.items())
    return f"Boucliers à {_n(s['level'])} : {detail}."


def _countermeasures(weapons, which) -> str | None:
    if not weapons:
        return None
    parts = []
    for key, label in (("decoy", "leurres"), ("noise", "brouillages")):
        if which in (key, "cm") and weapons.get(key) is not None:
            parts.append(f"{weapons[key]} {label}")
    return "Il reste " + " et ".join(parts) + "." if parts else None


def _duration(seconds) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} secondes"
    minutes, rest = divmod(seconds, 60)
    return f"{minutes} minutes {rest:02d}" if rest else f"{minutes} minutes"


def answer(topic: str, snap: dict | None) -> str | None:
    """Phrase de réponse, ou None si ce sujet doit suivre le chemin normal."""
    vehicle = (snap or {}).get("vehicle")
    actor = (snap or {}).get("actor")
    weapons = (snap or {}).get("weapons")

    if snap is None:
        return "La télémétrie n'est pas connectée." if topic in _SHIP_ONLY else None
    if topic in _SHIP_ONLY and not vehicle:
        return "Aucun vaisseau aux commandes."

    result = None
    if topic == "shields":
        result = _shields(vehicle) or "Ce véhicule n'a pas de bouclier."
    elif topic == "hull" and vehicle.get("hull") is not None:
        result = f"Coque à {_n(vehicle['hull'])}."
    elif topic == "h2" and vehicle.get("h2") is not None:
        result = f"Hydrogène à {_n(vehicle['h2'])}."
        if vehicle.get("qt") is not None:
            result = f"Hydrogène à {_n(vehicle['h2'])}, quantique à {_n(vehicle['qt'])}."
    elif topic == "qt" and vehicle.get("qt") is not None:
        result = f"Carburant quantique à {_n(vehicle['qt'])}."
    elif topic in ("decoy", "noise", "cm"):
        result = _countermeasures(weapons, topic)
    elif topic == "report":
        parts = [_shields(vehicle),
                 f"Coque à {_n(vehicle['hull'])}." if vehicle.get("hull") is not None else None,
                 f"Hydrogène à {_n(vehicle['h2'])}." if vehicle.get("h2") is not None else None,
                 f"Quantique à {_n(vehicle['qt'])}." if vehicle.get("qt") is not None else None]
        result = " ".join(p for p in parts if p) or None
    elif topic == "eta" and vehicle:
        qd = vehicle.get("qd") or {}
        if qd.get("eta_s") is not None:
            dest = f" à {qd['destination']}" if qd.get("destination") else ""
            result = f"Arrivée{dest} dans {_duration(qd['eta_s'])}."
        elif qd.get("destination"):
            result = f"Destination : {qd['destination']}."
    elif topic == "mode" and vehicle:
        label = {"nav": "NAV", "scm": "SCM", "stealth": "furtif"}.get(vehicle.get("master"))
        result = f"Mode {label}." if label else None
    elif topic == "vitals" and actor:
        parts = []
        if actor.get("health") is not None:
            parts.append(f"santé {_n(actor['health'])}")
        if actor.get("oxygen") is not None:
            parts.append(f"oxygène {_n(actor['oxygen'])}")
        result = (", ".join(parts).capitalize() + ".") if parts else None
    elif topic == "location" and actor and actor.get("location"):
        result = f"Position : {actor['location']}."
    elif topic == "contract" and actor and actor.get("contract"):
        c = actor["contract"]
        result = f"{c['title']} : {c['done']} objectifs sur {c['total']}."
        if c.get("objective"):
            result += f" En cours : {c['objective']}."

    if result is None and topic in _SHIP_ONLY:
        return "Le jeu ne donne pas cette information pour ce véhicule."
    return result
