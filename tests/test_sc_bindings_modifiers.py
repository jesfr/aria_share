"""
Tests de prise en compte des modificateurs (Alt gauche/droite, Ctrl gauche/droite, Maj)
et de la simulation DirectInput (scancodes matériels et extended keys).
"""
import pytest
import core.sc_bindings as sb


def test_sc_key_to_pyautogui_modifiers_french():
    """Vérifie la normalisation des variantes françaises des modificateurs."""
    assert sb._sc_key_to_pyautogui("alt gauche + r") == ["altleft", "r"]
    assert sb._sc_key_to_pyautogui("alt droite + l") == ["altright", "l"]
    assert sb._sc_key_to_pyautogui("altgr + l") == ["altright", "l"]
    assert sb._sc_key_to_pyautogui("alt gr + l") == ["altright", "l"]
    assert sb._sc_key_to_pyautogui("ctrl gauche + c") == ["ctrlleft", "c"]
    assert sb._sc_key_to_pyautogui("ctrl droite + up") == ["ctrlright", "up"]
    assert sb._sc_key_to_pyautogui("controle + c") == ["ctrlleft", "c"]
    assert sb._sc_key_to_pyautogui("contrôle + c") == ["ctrlleft", "c"]
    assert sb._sc_key_to_pyautogui("ctrl + c") == ["ctrlleft", "c"]
    assert sb._sc_key_to_pyautogui("maj + f5") == ["shiftleft", "f5"]
    assert sb._sc_key_to_pyautogui("maj droite + f5") == ["shiftright", "f5"]
    assert sb._sc_key_to_pyautogui("shift gauche + x") == ["shiftleft", "x"]
    assert sb._sc_key_to_pyautogui("shift droite + x") == ["shiftright", "x"]


def test_sc_key_to_pyautogui_sc_native_keys():
    """Vérifie les touches natives Star Citizen (lalt, ralt, rctrl, lctrl, lshift)."""
    assert sb._sc_key_to_pyautogui("lalt+r") == ["altleft", "r"]
    assert sb._sc_key_to_pyautogui("ralt+n") == ["altright", "n"]
    assert sb._sc_key_to_pyautogui("rctrl+down") == ["ctrlright", "down"]
    assert sb._sc_key_to_pyautogui("lctrl+c") == ["ctrlleft", "c"]
    assert sb._sc_key_to_pyautogui("lshift+s") == ["shiftleft", "s"]
    assert sb._sc_key_to_pyautogui("lalt+lshift+u") == ["altleft", "shiftleft", "u"]


def test_sc_key_to_pyautogui_compound_without_plus():
    """Vérifie la parsing de séparateurs par espace ou virgule."""
    assert sb._sc_key_to_pyautogui("alt droite l") == ["altright", "l"]
    assert sb._sc_key_to_pyautogui("ctrl c") == ["ctrlleft", "c"]
    assert sb._sc_key_to_pyautogui("alt gauche, r") == ["altleft", "r"]


def test_get_scancode_modifiers():
    """Vérifie les scancodes et le flag extended des modificateurs pour DirectInput."""
    # Alt gauche : scancode 0x38, non extended
    assert sb.get_scancode("altleft") == (0x38, False)
    # Alt droite (Alt Gr) : scancode 0x38, extended = True (préfixe 0xE0)
    assert sb.get_scancode("altright") == (0x38, True)
    # Ctrl gauche : scancode 0x1D, non extended
    assert sb.get_scancode("ctrlleft") == (0x1D, False)
    # Ctrl droite : scancode 0x1D, extended = True (préfixe 0xE0)
    assert sb.get_scancode("ctrlright") == (0x1D, True)
    # Maj gauche : scancode 0x2A, non extended
    assert sb.get_scancode("shiftleft") == (0x2A, False)
    # Maj droite : scancode 0x36, non extended
    assert sb.get_scancode("shiftright") == (0x36, False)


def test_get_scancode_navigation_extended():
    """Vérifie que les flèches et touches de navigation ont bien le flag extended."""
    for key in ("up", "down", "left", "right", "insert", "delete", "home", "end", "pageup", "pagedown"):
        scan, is_ext = sb.get_scancode(key)
        assert is_ext is True, f"La touche {key} devrait avoir is_extended=True"


def test_press_keys_sequencing_single_key(monkeypatch):
    """Vérifie le séquençage pour une touche unique."""
    sb._RECORDED_EVENTS.clear()
    monkeypatch.setattr(sb, "_RECORD_EVENTS", True)
    monkeypatch.setattr(sb.time, "sleep", lambda s: None)

    ok = sb._press_keys(["n"])
    assert ok is True
    # Doit avoir 1 Down puis 1 Up
    assert len(sb._RECORDED_EVENTS) == 2
    scancode, ext, is_up = sb._RECORDED_EVENTS[0]
    assert is_up is False
    scancode_up, ext_up, is_up2 = sb._RECORDED_EVENTS[1]
    assert is_up2 is True
    assert scancode == scancode_up


def test_press_keys_sequencing_combo_altright(monkeypatch):
    """
    Vérifie la séquence pour une combinaison avec Alt Droite (ex: Night Vision ralt+l ou ATC ralt+n).
    1. Alt droite DOWN (extended=True)
    2. Touche L DOWN
    3. Touche L UP
    4. Alt droite UP (extended=True)
    """
    sb._RECORDED_EVENTS.clear()
    monkeypatch.setattr(sb, "_RECORD_EVENTS", True)
    monkeypatch.setattr(sb.time, "sleep", lambda s: None)

    ok = sb._press_keys(["altright", "l"])
    assert ok is True
    assert len(sb._RECORDED_EVENTS) == 4

    # 1. Modificateur down
    scan0, ext0, is_up0 = sb._RECORDED_EVENTS[0]
    assert (scan0, ext0, is_up0) == (0x38, True, False)  # Alt droite DOWN

    # 2. Touche régulière down
    scan1, ext1, is_up1 = sb._RECORDED_EVENTS[1]
    assert is_up1 is False

    # 3. Touche régulière up
    scan2, ext2, is_up2 = sb._RECORDED_EVENTS[2]
    assert (scan2, ext2, is_up2) == (scan1, ext1, True)

    # 4. Modificateur up
    scan3, ext3, is_up3 = sb._RECORDED_EVENTS[3]
    assert (scan3, ext3, is_up3) == (0x38, True, True)  # Alt droite UP


def test_press_keys_sequencing_triple_combo(monkeypatch):
    """
    Vérifie l'ordre d'empilement LIFO pour les combinaisons multi-modificateurs :
    altleft down -> shiftleft down -> u down -> u up -> shiftleft up -> altleft up.
    """
    sb._RECORDED_EVENTS.clear()
    monkeypatch.setattr(sb, "_RECORD_EVENTS", True)
    monkeypatch.setattr(sb.time, "sleep", lambda s: None)

    ok = sb._press_keys(["altleft", "shiftleft", "u"])
    assert ok is True
    assert len(sb._RECORDED_EVENTS) == 6

    # Altleft down
    assert sb._RECORDED_EVENTS[0] == (0x38, False, False)
    # Shiftleft down
    assert sb._RECORDED_EVENTS[1] == (0x2A, False, False)
    # U down
    assert sb._RECORDED_EVENTS[2][2] is False
    # U up
    assert sb._RECORDED_EVENTS[3][2] is True
    # Shiftleft up
    assert sb._RECORDED_EVENTS[4] == (0x2A, False, True)
    # Altleft up
    assert sb._RECORDED_EVENTS[5] == (0x38, False, True)


def test_press_direct_resolves_french_string(monkeypatch):
    """Vérifie que _press_direct accepte une chaîne française et l'exécute."""
    sb._RECORDED_EVENTS.clear()
    monkeypatch.setattr(sb, "_RECORD_EVENTS", True)
    monkeypatch.setattr(sb.time, "sleep", lambda s: None)

    ok = sb._press_direct("alt droite + n")
    assert ok is True
    assert len(sb._RECORDED_EVENTS) == 4
    # Doit avoir envoyé altright (0x38, True)
    assert sb._RECORDED_EVENTS[0] == (0x38, True, False)
    assert sb._RECORDED_EVENTS[3] == (0x38, True, True)


def test_hold_key_delegates_with_duration(monkeypatch):
    """Vérifie que _hold_key transmet bien la durée à _press_keys."""
    called_duration = []
    monkeypatch.setattr(
        sb,
        "_press_keys",
        lambda keys, hold_duration=0.05: called_duration.append((keys, hold_duration)) or True
    )

    ok = sb._hold_key("alt gauche + r", 2.5)
    assert ok is True
    assert called_duration == [(["altleft", "r"], 2.5)]
