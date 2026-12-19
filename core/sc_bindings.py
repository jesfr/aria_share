"""
Parse le fichier XML de bindings Star Citizen.
Extrait les actions clavier (kb1_*) uniquement — celles simulables via pyautogui.
"""
import xml.etree.ElementTree as ET
import json
import re
import time
import sys
import ctypes
from ctypes import wintypes
import pyautogui
import pydirectinput
from pathlib import Path
from core.logger import log

_log = log("sc_bindings")

pyautogui.FAILSAFE = False
pydirectinput.FAILSAFE = False

# ── Définitions ctypes Windows SendInput (64-bit compatible, taille exacte 40 octets) ──
PUL = ctypes.POINTER(ctypes.c_ulong)

class KeyBdInput(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", PUL)
    ]

class MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", PUL)
    ]

class HardwareInput(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD)
    ]

class Input_I(ctypes.Union):
    _fields_ = [
        ("ki", KeyBdInput),
        ("mi", MouseInput),
        ("hi", HardwareInput)
    ]

class Input(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("ii", Input_I)
    ]

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

try:
    user32 = ctypes.windll.user32
except Exception:
    user32 = None

# Mode enregistrement pour les tests unitaires (évite tout appui réel pendant pytest)
_RECORD_EVENTS = False
_RECORDED_EVENTS: list[tuple[int, bool, bool]] = []  # (scancode, is_extended, is_up)

BINDINGS_FILE  = Path(__file__).parent.parent / "sc_bindings.json"   # actions perso exportées
KEYWORDS_FILE  = Path(__file__).parent.parent / "sc_keywords.json"   # mot-clé → action
ALL_ACTIONS_FILE = Path(__file__).parent.parent / "sc_all_actions.json"  # toutes les actions SC


def load_all_actions() -> dict:
    """Charge la base complète des actions SC (extraite de defaultProfile.xml)."""
    if ALL_ACTIONS_FILE.exists():
        return json.loads(ALL_ACTIONS_FILE.read_text(encoding="utf-8"))
    return {}


# ── PS/2 Scancodes (Set 1) utilisés par DirectInput (dinput.h) ────────────────
# Tuple: (scancode_matériel: int, is_extended: bool)
_SCANCODES = {
    # Modificateurs essentiels
    "altleft": (0x38, False),     # Alt gauche (DIK_LMENU)
    "altright": (0x38, True),     # Alt droite / Alt Gr (DIK_RMENU : 0x38 + 0xE0 prefix)
    "ctrlleft": (0x1D, False),    # Ctrl gauche (DIK_LCONTROL)
    "ctrlright": (0x1D, True),    # Ctrl droite (DIK_RCONTROL : 0x1D + 0xE0 prefix)
    "shiftleft": (0x2A, False),   # Maj gauche (DIK_LSHIFT)
    "shiftright": (0x36, False),  # Maj droite (DIK_RSHIFT)
    "winleft": (0x5B, True),      # Windows gauche
    "winright": (0x5C, True),     # Windows droite

    # Flèches et navigation
    "up": (0x48, True),           # Flèche haut (DIK_UP)
    "down": (0x50, True),         # Flèche bas (DIK_DOWN)
    "left": (0x4B, True),         # Flèche gauche (DIK_LEFT)
    "right": (0x4D, True),        # Flèche droite (DIK_RIGHT)
    "insert": (0x52, True),       # Inser
    "delete": (0x53, True),       # Suppr
    "home": (0x47, True),         # Début
    "end": (0x4F, True),          # Fin
    "pageup": (0x49, True),       # Page Haut
    "pagedown": (0x51, True),     # Page Bas

    # Touches système & contrôle
    "escape": (0x01, False),
    "space": (0x39, False),
    "enter": (0x1C, False),
    "tab": (0x0F, False),
    "backspace": (0x0E, False),
    "capslock": (0x3A, False),

    # Pavé numérique
    "num0": (0x52, False), "num1": (0x4F, False), "num2": (0x50, False),
    "num3": (0x51, False), "num4": (0x4B, False), "num5": (0x4C, False),
    "num6": (0x4D, False), "num7": (0x47, False), "num8": (0x48, False),
    "num9": (0x49, False),
    "decimal": (0x53, False),
    "divide": (0x35, True),       # / pavé numérique (extended)
    "multiply": (0x37, False),    # * pavé numérique
    "subtract": (0x4A, False),    # - pavé numérique
    "add": (0x4E, False),         # + pavé numérique
    "num_enter": (0x1C, True),    # Entrée pavé numérique (extended)

    # Touches de fonction
    "f1": (0x3B, False), "f2": (0x3C, False), "f3": (0x3D, False), "f4": (0x3E, False),
    "f5": (0x3F, False), "f6": (0x40, False), "f7": (0x41, False), "f8": (0x42, False),
    "f9": (0x43, False), "f10": (0x44, False), "f11": (0x57, False), "f12": (0x58, False),

    # Lettres de base
    "a": (0x1E, False), "b": (0x30, False), "c": (0x2E, False), "d": (0x20, False),
    "e": (0x12, False), "f": (0x21, False), "g": (0x22, False), "h": (0x23, False),
    "i": (0x17, False), "j": (0x24, False), "k": (0x25, False), "l": (0x26, False),
    "m": (0x32, False), "n": (0x31, False), "o": (0x18, False), "p": (0x19, False),
    "q": (0x10, False), "r": (0x13, False), "s": (0x1F, False), "t": (0x14, False),
    "u": (0x16, False), "v": (0x2F, False), "w": (0x11, False), "x": (0x2D, False),
    "y": (0x15, False), "z": (0x2C, False),

    # Chiffres rangée supérieure
    "1": (0x02, False), "2": (0x03, False), "3": (0x04, False), "4": (0x05, False),
    "5": (0x06, False), "6": (0x07, False), "7": (0x08, False), "8": (0x09, False),
    "9": (0x0A, False), "0": (0x0B, False),
}

MODIFIER_KEYS = {
    "altleft", "altright", "ctrlleft", "ctrlright",
    "shiftleft", "shiftright", "winleft", "winright"
}


# ── Traduction noms de touches SC / Français → clés canoniques ────────────────
_KEY_MAP = {
    # Numpad SC
    "np_0": "num0", "np_1": "num1", "np_2": "num2", "np_3": "num3",
    "np_4": "num4", "np_5": "num5", "np_6": "num6", "np_7": "num7",
    "np_8": "num8", "np_9": "num9",
    "np_decimal": "decimal", "np_divide": "divide",
    "np_multiply": "multiply", "np_subtract": "subtract", "np_add": "add",
    "np_enter": "num_enter",
    # Numpad générique & français
    "pave_0": "num0", "pave_1": "num1", "pave_2": "num2", "pave_3": "num3",
    "pave_4": "num4", "pave_5": "num5", "pave_6": "num6", "pave_7": "num7",
    "pave_8": "num8", "pave_9": "num9",
    "pave0": "num0", "pave1": "num1", "pave2": "num2", "pave3": "num3",
    "pave4": "num4", "pave5": "num5", "pave6": "num6", "pave7": "num7",
    "pave8": "num8", "pave9": "num9",
    "num0": "num0", "num1": "num1", "num2": "num2", "num3": "num3",
    "num4": "num4", "num5": "num5", "num6": "num6", "num7": "num7",
    "num8": "num8", "num9": "num9",

    # Alt gauche
    "lalt": "altleft",
    "altleft": "altleft",
    "alt_left": "altleft",
    "alt gauche": "altleft",
    "alt_gauche": "altleft",
    "altgauche": "altleft",
    "left alt": "altleft",
    "leftalt": "altleft",
    "alt": "altleft",

    # Alt droite / Alt Gr
    "ralt": "altright",
    "altright": "altright",
    "alt_right": "altright",
    "alt droite": "altright",
    "alt_droite": "altright",
    "altdroite": "altright",
    "alt droit": "altright",
    "right alt": "altright",
    "rightalt": "altright",
    "altgr": "altright",
    "alt gr": "altright",
    "alt_gr": "altright",

    # Ctrl gauche
    "lctrl": "ctrlleft",
    "ctrlleft": "ctrlleft",
    "ctrl_left": "ctrlleft",
    "ctrl gauche": "ctrlleft",
    "ctrl_gauche": "ctrlleft",
    "ctrlgauche": "ctrlleft",
    "left ctrl": "ctrlleft",
    "leftctrl": "ctrlleft",
    "ctrl": "ctrlleft",
    "control": "ctrlleft",
    "controle": "ctrlleft",
    "contrôle": "ctrlleft",
    "control gauche": "ctrlleft",
    "controle gauche": "ctrlleft",
    "contrôle gauche": "ctrlleft",

    # Ctrl droite
    "rctrl": "ctrlright",
    "ctrlright": "ctrlright",
    "ctrl_right": "ctrlright",
    "ctrl droite": "ctrlright",
    "ctrl_droite": "ctrlright",
    "ctrldroite": "ctrlright",
    "ctrl droit": "ctrlright",
    "right ctrl": "ctrlright",
    "rightctrl": "ctrlright",
    "control droite": "ctrlright",
    "controle droite": "ctrlright",
    "contrôle droite": "ctrlright",

    # Shift / Maj gauche
    "lshift": "shiftleft",
    "shiftleft": "shiftleft",
    "shift_left": "shiftleft",
    "shift gauche": "shiftleft",
    "shift_gauche": "shiftleft",
    "shiftgauche": "shiftleft",
    "left shift": "shiftleft",
    "leftshift": "shiftleft",
    "shift": "shiftleft",
    "maj": "shiftleft",
    "maj gauche": "shiftleft",
    "maj_gauche": "shiftleft",
    "majgauche": "shiftleft",

    # Shift / Maj droite
    "rshift": "shiftright",
    "shiftright": "shiftright",
    "shift_right": "shiftright",
    "shift droite": "shiftright",
    "shift_droite": "shiftright",
    "shiftdroite": "shiftright",
    "right shift": "shiftright",
    "rightshift": "shiftright",
    "maj droite": "shiftright",
    "maj_droite": "shiftright",
    "majdroite": "shiftright",
    "maj droit": "shiftright",
    "shift droit": "shiftright",

    # Windows
    "win": "winleft", "lwin": "winleft", "rwin": "winright",
    "winleft": "winleft", "winright": "winright", "windows": "winleft",

    # Spéciales / Navigation
    "space": "space", "espace": "space",
    "enter": "enter", "entree": "enter", "entrée": "enter",
    "tab": "tab", "tabulation": "tab",
    "backspace": "backspace", "retour": "backspace", "retour arriere": "backspace",
    "retour arrière": "backspace", "effacer": "backspace",
    "delete": "delete", "suppr": "delete", "supprimer": "delete",
    "insert": "insert", "inser": "insert", "insérer": "insert",
    "home": "home", "debut": "home", "début": "home",
    "end": "end", "fin": "end",
    "pgup": "pageup", "pageup": "pageup", "page up": "pageup",
    "pgdn": "pagedown", "pagedown": "pagedown", "page down": "pagedown",
    "up": "up", "haut": "up",
    "down": "down", "bas": "down",
    "left": "left", "gauche": "left",
    "right": "right", "droite": "right",
    "escape": "escape", "esc": "escape", "echap": "escape", "échap": "escape",
    "capslock": "capslock",

    # F-keys
    "f1": "f1", "f2": "f2", "f3": "f3", "f4": "f4", "f5": "f5", "f6": "f6",
    "f7": "f7", "f8": "f8", "f9": "f9", "f10": "f10", "f11": "f11", "f12": "f12",
}


def get_scancode(key: str) -> tuple[int, bool] | None:
    """Retourne (scancode_matériel, est_extended) pour une touche donnée."""
    k = key.strip().lower()
    # 1. Clés spéciales fixes (modificateurs, nav, F-keys, numpad)
    if k in _SCANCODES:
        return _SCANCODES[k]
    # 2. Caractère unique : disposition active de l'utilisateur (AZERTY / QWERTY) sous Windows
    if len(k) == 1 and sys.platform == "win32" and user32 is not None:
        try:
            vk_res = user32.VkKeyScanW(ord(k))
            if vk_res != -1:
                vk = vk_res & 0xFF
                scan = user32.MapVirtualKeyW(vk, 0)
                if scan:
                    return (scan, False)
        except Exception:
            pass
    return None


def _send_key_event(scancode: int, is_extended: bool, is_up: bool) -> bool:
    """Envoie un événement scancode matériel à Windows via SendInput."""
    if _RECORD_EVENTS or "pytest" in sys.modules:
        _RECORDED_EVENTS.append((scancode, is_extended, is_up))
        return True

    if sys.platform != "win32" or user32 is None:
        return False

    flags = KEYEVENTF_SCANCODE
    if is_extended:
        flags |= KEYEVENTF_EXTENDEDKEY
    if is_up:
        flags |= KEYEVENTF_KEYUP

    extra = ctypes.c_ulong(0)
    ii = Input_I()
    ii.ki = KeyBdInput(0, scancode, flags, 0, ctypes.pointer(extra))
    x = Input(ctypes.c_ulong(INPUT_KEYBOARD), ii)
    res = user32.SendInput(1, ctypes.pointer(x), ctypes.sizeof(x))
    if res != 1:
        err = ctypes.GetLastError()
        if err == 5:
            _log.warning(
                "SendInput: accès refusé (code 5). Si Star Citizen est lancé en Administrateur, "
                "lancez également ARIA en Administrateur."
            )
        else:
            _log.error(f"SendInput échec: code {err}")
        return False
    return True


def _send_key_down(key: str) -> bool:
    scan_info = get_scancode(key)
    if scan_info is None:
        _log.warning(f"Touche inconnue ou non simulable: {key}")
        return False
    scancode, is_extended = scan_info
    return _send_key_event(scancode, is_extended, is_up=False)


def _send_key_up(key: str) -> bool:
    scan_info = get_scancode(key)
    if scan_info is None:
        return False
    scancode, is_extended = scan_info
    return _send_key_event(scancode, is_extended, is_up=True)


def _sc_key_to_pyautogui(sc_key: str) -> list[str] | None:
    """
    Convertit une touche ou combinaison (ex: 'lalt+r', 'alt droite + l', 'np_8') en liste canonique.
    Retourne None si non simulable (joystick, axe, vide).
    """
    if not sc_key or not sc_key.strip() or sc_key.startswith("js") or sc_key.startswith("mo"):
        return None

    raw = sc_key.strip().lower().replace(",", "+")

    # Séparer par '+' si présent
    if "+" in raw:
        raw_parts = [p.strip() for p in raw.split("+") if p.strip()]
    else:
        # Pas de '+', vérifier si token direct
        if raw in _KEY_MAP:
            return [_KEY_MAP[raw]]
        # Si la chaîne contient des espaces (ex: 'alt droite l' ou 'ctrl c')
        words = raw.split()
        if len(words) >= 2:
            two_words = f"{words[0]} {words[1]}"
            if two_words in _KEY_MAP:
                raw_parts = [two_words] + words[2:]
            elif words[0] in _KEY_MAP:
                raw_parts = [words[0]] + words[1:]
            else:
                raw_parts = words
        else:
            raw_parts = [raw]

    result = []
    for p in raw_parts:
        p_clean = " ".join(p.split())
        if p_clean in _KEY_MAP:
            result.append(_KEY_MAP[p_clean])
        elif len(p_clean) == 1:
            result.append(p_clean)
        elif p_clean.startswith("np_"):
            mapped = _KEY_MAP.get(p_clean)
            if mapped:
                result.append(mapped)
            else:
                return None
        elif p_clean in _SCANCODES:
            result.append(p_clean)
        else:
            result.append(p_clean)
    return result if result else None
    return result if result else None


def parse_xml(xml_path: str) -> dict:
    """
    Parse le XML SC et retourne {action_name: {"keys": [...], "input_raw": "..."}}
    Garde uniquement les actions avec au moins un binding clavier.
    """
    tree = ET.parse(xml_path)
    root = tree.getroot()
    actions = {}

    for actionmap in root.findall("actionmap"):
        for action in actionmap.findall("action"):
            name = action.get("name", "")
            for rebind in action.findall("rebind"):
                inp = rebind.get("input", "").strip()
                if inp.startswith("kb1_"):
                    key_str = inp[4:]  # retire "kb1_"
                    keys = _sc_key_to_pyautogui(key_str)
                    if keys:
                        actions[name] = {
                            "input_raw": inp,
                            "keys": keys,
                            "category": actionmap.get("name", ""),
                        }
                        break  # on garde le premier binding clavier

    return actions


def load_bindings() -> dict:
    if BINDINGS_FILE.exists():
        return json.loads(BINDINGS_FILE.read_text(encoding="utf-8"))
    return {}


def save_bindings(bindings: dict):
    BINDINGS_FILE.write_text(json.dumps(bindings, indent=2, ensure_ascii=False), encoding="utf-8")


def import_xml(xml_path: str) -> int:
    """Importe le XML et sauvegarde les bindings. Retourne le nombre d'actions importées."""
    bindings = parse_xml(xml_path)
    save_bindings(bindings)
    return len(bindings)


def load_keywords() -> dict:
    """Retourne {keyword_lower: action_name}"""
    if KEYWORDS_FILE.exists():
        return json.loads(KEYWORDS_FILE.read_text(encoding="utf-8"))
    return {}


def save_keywords(keywords: dict):
    KEYWORDS_FILE.write_text(json.dumps(keywords, indent=2, ensure_ascii=False), encoding="utf-8")


def _hold_key(key: str, duration: float) -> bool:
    """Maintient une touche ou combinaison appuyée pendant `duration` secondes (ex: Backspace 3s = auto-destruction)."""
    parsed = _sc_key_to_pyautogui(key)
    if not parsed:
        parsed = [p.strip() for p in key.split("+") if p.strip()]
    _log.info(f"Hold key: {parsed} pendant {duration}s")
    return _press_keys(parsed, hold_duration=duration)


def _press_direct(key: str) -> bool:
    """Appuie directement sur une touche ou combinaison sans passer par une action SC."""
    parsed = _sc_key_to_pyautogui(key)
    if not parsed:
        parsed = [p.strip() for p in key.split("+") if p.strip()]
    return _press_keys(parsed)


def _press_keys(keys: list[str], hold_duration: float = 0.05) -> bool:
    """
    Simule l'appui d'une touche ou combinaison pour DirectInput (Star Citizen).
    Séquençage fiable :
    1. Enfonce tous les modificateurs (Alt gauche/droite, Ctrl gauche/droite, Maj).
    2. Pause de synchronisation (30 ms) pour que le moteur DirectInput prenne en compte le modificateur.
    3. Enfonce les touches principales.
    4. Maintient enfoncé pendant au moins 50 ms (ou hold_duration) pour garantir la détection par la boucle de rendu.
    5. Relâche les touches principales.
    6. Pause de synchronisation (30 ms).
    7. Relâche tous les modificateurs en ordre inverse.
    """
    if not keys:
        _log.warning("_press_keys appelé avec liste vide")
        return False

    # Normalisation des touches via _KEY_MAP
    mapped = []
    for k in keys:
        k_clean = k.strip().lower()
        mapped.append(_KEY_MAP.get(k_clean, k_clean))

    _log.info(f"Appui touche(s): {mapped} (hold={hold_duration:.2f}s)")

    # Séparation modificateurs vs touches régulières
    modifiers = [k for k in mapped if k in MODIFIER_KEYS]
    regular_keys = [k for k in mapped if k not in MODIFIER_KEYS]

    # Si la combinaison ne contient QUE des modificateurs (ex: touche boost = shiftleft)
    if not regular_keys and modifiers:
        regular_keys = modifiers
        modifiers = []

    try:
        # 1. Enfoncer les modificateurs
        for m in modifiers:
            _send_key_down(m)

        if modifiers:
            time.sleep(0.03)

        # 2. Enfoncer les touches régulières
        for k in regular_keys:
            _send_key_down(k)

        # 3. Maintenir enfoncé (au moins 50ms pour échantillonnage DirectInput)
        duration = max(0.05, float(hold_duration))
        time.sleep(duration)

        # 4. Relâcher les touches régulières
        for k in reversed(regular_keys):
            _send_key_up(k)

        if modifiers:
            time.sleep(0.03)

        # 5. Relâcher les modificateurs en ordre inverse
        for m in reversed(modifiers):
            _send_key_up(m)

    except Exception as e:
        _log.error(f"Erreur simulation touche DirectInput: {e}")
        # En cas d'erreur inattendue, forcer la libération de toutes les touches
        for k in mapped:
            try:
                _send_key_up(k)
            except Exception:
                pass
        return False

    return True


# Patch de compatibilité pour pydirectinput
try:
    if "pytest" not in sys.modules and hasattr(pydirectinput, "KEYBOARD_MAPPING"):
        pydirectinput.KEYBOARD_MAPPING["altright"] = 0x38
        pydirectinput.KEYBOARD_MAPPING["ctrlright"] = 0x1D
        pydirectinput.KEYBOARD_MAPPING["ralt"] = 0x38
        pydirectinput.KEYBOARD_MAPPING["lalt"] = 0x38
        pydirectinput.KEYBOARD_MAPPING["rctrl"] = 0x1D
        pydirectinput.KEYBOARD_MAPPING["lctrl"] = 0x1D
        pydirectinput.KEYBOARD_MAPPING["altleft"] = 0x38
        pydirectinput.KEYBOARD_MAPPING["ctrlleft"] = 0x1D
        pydirectinput.KEYBOARD_MAPPING["shiftleft"] = 0x2A
        pydirectinput.KEYBOARD_MAPPING["shiftright"] = 0x36
        pydirectinput.KEYBOARD_MAPPING["lshift"] = 0x2A
        pydirectinput.KEYBOARD_MAPPING["rshift"] = 0x36
except Exception:
    pass


def get_action_binding(action_name: str) -> list[str] | None:
    """
    Retourne la liste des touches associées à une action (perso ou défaut SC),
    ou None si aucune touche clavier n'est configurée.
    """
    # 1. Bindings perso exportés
    bindings = load_bindings()
    action = bindings.get(action_name)
    if action and action.get("keys"):
        return list(action["keys"])

    # 2. Base complète SC (sc_all_actions.json)
    all_actions = load_all_actions()
    action = all_actions.get(action_name)
    if action:
        kb_bindings = [b for b in action.get("bindings", []) if b.get("device") == "keyboard"]
        if kb_bindings:
            keys_str = kb_bindings[0].get("input", "")
            if keys_str:
                keys = [k.strip() for k in keys_str.split("+") if k.strip()]
                if keys:
                    return keys
    return None


def trigger_action(action_name: str) -> bool:
    """
    Déclenche une action SC par son nom technique.
    Cherche d'abord dans les bindings perso exportés, puis dans la base complète SC.
    """
    _log.info(f"trigger_action: '{action_name}'")

    # 1. Bindings exportés (priorité)
    bindings = load_bindings()
    action = bindings.get(action_name)
    if action and action.get("keys"):
        _log.info(f"  -> binding perso trouvé: {action['keys']}")
        return _press_keys(action["keys"])

    # 2. Base complète SC (sc_all_actions.json)
    all_actions = load_all_actions()
    action = all_actions.get(action_name)
    if action:
        kb_bindings = [b for b in action.get("bindings", []) if b.get("device") == "keyboard"]
        if kb_bindings:
            keys_str = kb_bindings[0].get("input", "")
            keys = [k.strip() for k in keys_str.split("+") if k.strip()]
            if keys:
                _log.info(f"  -> binding SC trouvé: {keys}")
                return _press_keys(keys)
        _log.warning(f"  -> action trouvée mais aucun binding clavier: {action_name}")
    else:
        _log.warning(f"  -> action introuvable: {action_name}")

    return False


def _execute_keyword_value(kw: str, value) -> str | None:
    """
    Exécute la valeur associée à un mot-clé.
    - str  → action SC (via trigger_action)
    - dict → commande directe {"type": "hold_key"|"key", "key": "...", "duration": float}
    Retourne un identifiant de résultat si l'action a réellement été exécutée (touche pressée),
    ou None en cas d'échec ou d'absence de touche configurée.
    """
    if isinstance(value, str):
        ok = trigger_action(value)
        return value if ok else None
    elif isinstance(value, dict):
        key = str(value.get("key", "")).strip()
        if not key:
            _log.warning(f"Commande directe '{kw}' sans touche définie")
            return None
        duration = float(value.get("duration", 0))
        if duration > 0:
            ok = _hold_key(key, duration)
        else:
            ok = _press_direct(key)
        if ok:
            return f"direct:{key}:{duration}s"
        return None
    _log.warning(f"Valeur keyword inconnue pour '{kw}': {value!r}")
    return None


def _normalize_kw(s: str) -> str:
    """Supprime accents et tirets pour comparaison floue (éjection ~ ejection)."""
    import unicodedata
    return ''.join(
        c for c in unicodedata.normalize('NFD', s.lower().replace('-', '').replace(' ', ''))
        if unicodedata.category(c) != 'Mn'
    )


_GENERIC_MATCH_WORDS = {
    "de", "du", "le", "la", "les", "un", "une", "l", "d", "des",
    "mode", "active", "activer", "allume", "allumer", "éteins", "éteindre",
    "bascule", "basculer", "toggle",
}


def resolve_keyword(keyword: str) -> tuple[str, object] | None:
    """
    Resout un mot-cle vers (mot-cle stocke, valeur) SANS rien executer --
    meme logique de correspondance a 4 niveaux que trigger_by_keyword().

    Separe expres de l'execution : permet a l'appelant (core/ai.py) de
    verifier si l'ACTION RESOLUE est dangereuse avant de presser quoi que
    ce soit -- pas seulement la phrase brute de l'utilisateur, qui peut ne
    contenir aucun mot dangereux alors que le mot-cle configure mene quand
    meme a une action sensible (ex: un mot-cle perso "sortie d'urgence"
    mappe vers l'action SC "v_eject" sans que "eject" apparaisse nulle part
    dans ce que l'utilisateur a dit).
    """
    keywords = load_keywords()
    kw_lower = keyword.lower().strip()
    if not keywords:
        return None

    # Correspondance exacte d'abord
    if kw_lower in keywords:
        return kw_lower, keywords[kw_lower]

    # Correspondance accent-insensible (éjection ~ ejection, auto-destruction ~ autodestruction)
    kw_norm = _normalize_kw(kw_lower)
    for kw, value in keywords.items():
        if _normalize_kw(kw) == kw_norm:
            return kw, value

    # Correspondance partielle (substring)
    for kw, value in keywords.items():
        if kw in kw_lower or kw_lower in kw:
            return kw, value

    # Correspondance par mots communs (ex: "vision nocturne" ~ "vision de nuit")
    kw_words = set(kw_lower.split())
    for kw, value in keywords.items():
        stored_words = set(kw.split()) - _GENERIC_MATCH_WORDS
        query_words  = kw_words - _GENERIC_MATCH_WORDS
        if stored_words and query_words:
            common = stored_words & query_words
            if common and len(common) >= max(1, len(stored_words) - 1):
                return kw, value

    return None


def check_keyword_binding(keyword: str) -> tuple[bool, str | None, object | None]:
    """
    Vérifie si un mot-clé est configuré et s'il possède une touche physique prête à être exécutée.
    Retourne (has_binding, keyword_resolu, action_ou_dict):
    - has_binding: True si une touche ou commande est configurée, False sinon.
    - keyword_resolu: le mot-clé reconnu dans la configuration, ou None si inconnu.
    - action_ou_dict: l'action SC (str) ou commande directe (dict).
    """
    resolved = resolve_keyword(keyword)
    if not resolved:
        return False, None, None
    kw, value = resolved
    if isinstance(value, str):
        keys = get_action_binding(value)
        return (keys is not None and len(keys) > 0), kw, value
    elif isinstance(value, dict):
        key = str(value.get("key", "")).strip()
        return bool(key), kw, value
    return False, kw, value


def trigger_by_keyword(keyword: str) -> str | None:
    """
    Cherche un mot-clé dans les keywords configurés et déclenche l'action.
    Supporte les actions SC (str) et les commandes directes (dict).
    Retourne un identifiant de l'action déclenchée, ou None en cas d'échec ou d'absence de touche configurée.
    """
    kw_lower = keyword.lower().strip()
    keywords = load_keywords()
    _log.info(f"trigger_by_keyword: '{kw_lower}' ({len(keywords)} keywords configurés)")

    if not keywords:
        _log.warning("  -> aucun keyword configuré (sc_keywords.json vide ou absent)")
        return None

    resolved = resolve_keyword(keyword)
    if resolved is None:
        _log.warning(f"  -> aucun keyword ne correspond à '{kw_lower}'")
        _log.debug(f"     keywords disponibles: {list(keywords.keys())}")
        return None

    kw, value = resolved
    _log.info(f"  -> résolu: '{kw}' -> {value!r}")
    return _execute_keyword_value(kw, value)
