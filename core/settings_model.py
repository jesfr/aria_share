"""
Modele des reglages editables d'ARIA -- source unique partagee par la fenetre
Parametres du PC (ui/settings_dialog.py) et l'ecran Xeneon Edge (widget iCUE,
via core/settings_api.py). Session AS.

Toute regle de validation vit ici : les deux interfaces affichent les memes
erreurs et aucune ne peut enregistrer une valeur que l'autre refuserait.
"""
from core import hotkey, providers, telemetry
from core.telemetry import alerts

TTS_ENGINES = ("auto", "kokoro", "edge", "piper")

# cle -> (type attendu, bornes ou choix eventuels)
EDITABLE = {
    "hotkey":                  ("str", None),
    "capture_hotkey":          ("str", None),
    "joystick_binding":        ("joystick", None),     # {"joy": int, "button": int} ou None
    "joystick_binding_2":      ("joystick", None),     # {"joy": int, "button": int} ou None
    "tts_engine":              ("choice", TTS_ENGINES),
    "local_whisper_prefilter": ("bool", None),
    "font_size":               ("int", (8, 14)),
    "overlay_fade_seconds":    ("int", (0, 300)),
    "telemetry_enabled":       ("bool", None),
    "telemetry_port":          ("int", (1024, 65535)),
    "screenshot_folder":       ("str", None),
    "gamelog_path":            ("str", None),
    "capture_monitor":         ("int", (1, 8)),
    "xeneon_bridge_enabled":   ("bool", None),
    "xeneon_bridge_port":      ("int", (1024, 65535)),
    "starhead_enabled":        ("bool", None),
    "starhead_tools":          ("tools", None),
    "ai_provider":             ("choice", tuple(providers.PROVIDERS)),
    "ai_model":                ("str", None),
    "ai_base_url":             ("str", None),
    "stt_engine":              ("choice", ("auto", "local", "groq")),
}

# Seuils d'alerte : une cle « alert_<nom> » par entree de DEFAULT_THRESHOLDS
# (source unique). Pourcentages 0-100, comptes (leurres, bruit) 0-500, 0 = coupee.
for _name, _default in telemetry.DEFAULT_THRESHOLDS.items():
    EDITABLE["alert_" + _name] = (
        ("bool", None) if isinstance(_default, bool)
        else ("int", (0, 100 if _name in alerts.PERCENT_KEYS else 500)))

# Secrets : saisis dans la fenetre du PC uniquement, jamais lus ni ecrits de l'exterieur
SECRET_KEYS = ("telemetry_passphrase",)
# Fenetre du PC uniquement : une adresse changee de l'exterieur recevrait la cle
PC_ONLY_KEYS = ("ai_base_url",)

# (seuil d'avertissement, seuil critique, libelle)
_LEVELS = (("shields", "Boucliers"), ("hull", "Coque"), ("h2", "Hydrogène"), ("qt", "Quantique"))


def current_values(cfg: dict) -> dict:
    """Valeurs editables telles qu'affichees (defauts appliques)."""
    from core import starhead
    out = {k: cfg.get(k) for k in EDITABLE if k not in PC_ONLY_KEYS}
    out["hotkey"] = cfg.get("hotkey", "f17")
    out["capture_hotkey"] = cfg.get("capture_hotkey", "f18")
    out["joystick_binding"] = cfg.get("joystick_binding") or None
    out["joystick_binding_2"] = cfg.get("joystick_binding_2") or None
    out["tts_engine"] = cfg.get("tts_engine", "kokoro")
    out["local_whisper_prefilter"] = bool(cfg.get("local_whisper_prefilter"))
    out["font_size"] = int(cfg.get("font_size", 8))
    out["overlay_fade_seconds"] = int(cfg.get("overlay_fade_seconds", 30))
    out["telemetry_enabled"] = bool(cfg.get("telemetry_enabled", True))
    out["telemetry_port"] = int(cfg.get("telemetry_port") or telemetry.DEFAULT_PORT)
    # valeurs effectivement utilisees par le moteur d'alertes
    for name, value in telemetry.thresholds_from(cfg).items():
        out["alert_" + name] = value
    out["screenshot_folder"] = cfg.get("screenshot_folder", "")
    out["gamelog_path"] = cfg.get("gamelog_path", "")
    out["capture_monitor"] = int(cfg.get("capture_monitor", 1))
    out["xeneon_bridge_enabled"] = bool(cfg.get("xeneon_bridge_enabled"))
    out["xeneon_bridge_port"] = int(cfg.get("xeneon_bridge_port", 8865))
    out["starhead_enabled"] = bool(cfg.get("starhead_enabled", True))
    out["starhead_tools"] = list(starhead.enabled_names(cfg))
    out["ai_provider"] = providers.current_id(cfg)
    out["ai_model"] = cfg.get("ai_model", "")
    out["stt_engine"] = cfg.get("stt_engine", "auto")
    return out


def problems(values: dict) -> list[str]:
    """Erreurs bloquantes, en francais (Enregistrer refuse tant qu'il y en a)."""
    probs = []
    hk = (values.get("hotkey") or "").strip()
    cap = (values.get("capture_hotkey") or "").strip()
    if not hk:
        probs.append("Aucune touche pour parler.")
    elif hotkey._parse_key(hk) is None:
        probs.append(f"Touche « {hk} » non reconnue.")
    if cap and cap.lower() == hk.lower():
        probs.append("Même touche pour parler et pour la capture d'écran.")
    # Presente seulement depuis la fenetre PC ; le message ne la cite jamais
    phrase = (values.get("telemetry_passphrase") or "").strip()
    if not all(" " <= c <= "~" for c in phrase):
        probs.append("Phrase de passe : caractère non pris en charge, recopie-la depuis le jeu.")
    if (values.get("xeneon_bridge_enabled")
            and values.get("telemetry_port") == values.get("xeneon_bridge_port")):
        probs.append("La télémétrie et le pont Xeneon doivent utiliser des ports différents.")
    if values.get("ai_provider") == "custom":
        # l'adresse n'est pas transmise à l'écran Xeneon : vérifiée seulement si présente
        url = (values.get("ai_base_url", "https://") or "").strip().lower()
        local = url.startswith(("http://localhost", "http://127.0.0.1"))
        if not (url.startswith("https://") or local):
            probs.append("Service personnalisé : l'adresse doit commencer par https:// (ou http://localhost).")
        if not (values.get("ai_model") or "").strip():
            probs.append("Service personnalisé : indique le nom du modèle.")
    return probs


def warnings(values: dict) -> list[str]:
    """Avertissements non bloquants."""
    out = []
    if len((values.get("hotkey") or "").strip()) == 1:
        out.append("Touche lettre/chiffre : elle se déclenchera aussi en tapant du texte.")
    for key, label in _LEVELS:
        warn, crit = values.get(f"alert_{key}_warn"), values.get(f"alert_{key}_crit")
        if warn and crit and crit >= warn:
            out.append(f"{label} : le seuil critique devrait être sous le seuil d'avertissement.")
    return out


def sanitize(changes: dict) -> tuple[dict, list[str]]:
    """Filtre et convertit des changements recus de l'exterieur (widget).
    Retourne (valeurs propres, erreurs de format). Les cles inconnues sont
    refusees : le widget ne peut ecrire que ce que la fenetre PC peut ecrire."""
    from core import starhead
    clean, errors = {}, []
    for key, value in (changes or {}).items():
        if key in SECRET_KEYS:
            errors.append("La phrase de passe se règle uniquement dans les Paramètres du PC.")
            continue
        if key in PC_ONLY_KEYS:
            errors.append("L'adresse du service d'IA se règle uniquement dans les Paramètres du PC.")
            continue
        spec = EDITABLE.get(key)
        if spec is None:
            errors.append(f"Réglage inconnu : {key}")
            continue
        kind, arg = spec
        try:
            if kind == "str":
                if not isinstance(value, str) or len(value) > 1024:
                    raise ValueError
                clean[key] = value.strip()
            elif kind == "bool":
                if not isinstance(value, bool):
                    raise ValueError
                clean[key] = value
            elif kind == "int":
                if isinstance(value, bool):
                    raise ValueError
                v = int(value)
                lo, hi = arg
                if not lo <= v <= hi:
                    raise ValueError
                clean[key] = v
            elif kind == "choice":
                if value not in arg:
                    raise ValueError
                clean[key] = value
            elif kind == "joystick":
                if value is None:
                    clean[key] = None
                else:
                    joy, btn = int(value["joy"]), int(value["button"])
                    if not (0 <= joy <= 15 and 0 <= btn <= 127):
                        raise ValueError
                    clean[key] = {"joy": joy, "button": btn}
            elif kind == "tools":
                if not isinstance(value, list):
                    raise ValueError
                clean[key] = [n for n in starhead.ALL_TOOLS if n in set(value)]
        except (ValueError, TypeError, KeyError):
            errors.append(f"Valeur invalide pour {key}")
    return clean, errors


def merge_into_config(cfg: dict, values: dict) -> dict:
    """Ecrit des valeurs editables dans une copie de config (joystick None = retire)."""
    out = dict(cfg)
    out.update(values)
    if "joystick_binding" in values and values["joystick_binding"] is None:
        out.pop("joystick_binding", None)
    if "joystick_binding_2" in values and values["joystick_binding_2"] is None:
        out.pop("joystick_binding_2", None)
    return out
