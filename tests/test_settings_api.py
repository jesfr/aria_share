"""
Session AS -- core/settings_api.py (Parametres pilotes depuis l'ecran Xeneon).
Aucun fichier reel : config, telemetrie, profil, bindings sont remplaces.
"""
import json

import pytest

import core.config as config
import core.hotkey as hk
import core.profile as profile
import core.sc_bindings as scb
import core.settings_api as sapi
import core.telemetry as telemetry

_CFG = {"hotkey": "page_up", "capture_hotkey": "page_down", "tts_engine": "auto",
        "font_size": 8, "overlay_fade_seconds": 30, "joystick_binding": {"joy": 1, "button": 30},
        "telemetry_passphrase": "tres-secret-42"}


@pytest.fixture
def api(monkeypatch):
    store = {"cfg": dict(_CFG), "applied": [], "panel": []}
    monkeypatch.setattr(config, "load", lambda: dict(store["cfg"]))
    monkeypatch.setattr(config, "save", lambda c: store.__setitem__("cfg", dict(c)))
    monkeypatch.setattr(hk, "list_joysticks", lambda: ["1: Throttle"])
    monkeypatch.setattr(telemetry, "get_status",
                        lambda: {"state": "connected", "message": "Connecté au jeu"})
    monkeypatch.setattr(scb, "load_bindings", lambda: {})
    monkeypatch.setattr(scb, "load_keywords", lambda: {})
    monkeypatch.setattr(profile, "load", lambda: {"main_ship": "F8C"})
    a = sapi.SettingsApi(apply_settings=store["applied"].append,
                         set_telemetry_panel=store["panel"].append,
                         telemetry_panel_visible=lambda: True)
    a.store = store
    return a


def test_get_settings_values_and_meta(api):
    status, data = api.handle("GET", "/settings", {}, None)
    assert status == 200
    assert data["values"]["hotkey"] == "page_up"
    assert data["values"]["joystick_binding"] == {"joy": 1, "button": 30}
    assert len(data["values"]["starhead_tools"]) == 14
    assert data["meta"]["joysticks"] == [{"index": 1, "name": "Throttle"}]
    assert data["meta"]["telemetry"] == {"state": "connected", "message": "Connecté au jeu",
                                         "passphrase_set": True, "panel_visible": True}
    assert "hud" not in data["meta"]
    assert data["values"]["telemetry_enabled"] is True
    assert data["values"]["telemetry_port"] == telemetry.DEFAULT_PORT
    for name, default in telemetry.DEFAULT_THRESHOLDS.items():
        assert data["values"]["alert_" + name] == default
    assert data["problems"] == []


def test_save_valid_change_persists_and_applies(api):
    status, data = api.handle("POST", "/settings", {}, {"values": {"font_size": 12, "telemetry_enabled": False}})
    assert status == 200 and data["ok"]
    assert api.store["cfg"]["font_size"] == 12 and api.store["cfg"]["telemetry_enabled"] is False
    assert api.store["cfg"]["hotkey"] == "page_up"              # le reste est conserve
    assert len(api.store["applied"]) == 1


def test_save_rejects_conflicts_and_bad_values(api):
    status, data = api.handle("POST", "/settings", {}, {"values": {"capture_hotkey": "page_up"}})
    assert status == 400 and "Même touche" in data["problems"][0]
    status, data = api.handle("POST", "/settings", {}, {"values": {"font_size": 99}})
    assert status == 400
    status, data = api.handle("POST", "/settings", {}, {"values": {"data_dir": "C:/ailleurs"}})
    assert status == 400 and "inconnu" in data["problems"][0]
    assert api.store["applied"] == [] and api.store["cfg"]["font_size"] == 8


def test_save_refused_while_pc_dialog_open(api):
    api._pc_dialog_open = lambda: True
    status, data = api.handle("POST", "/settings", {}, {"values": {"font_size": 10}})
    assert status == 409 and api.store["applied"] == []


def test_joystick_can_be_removed(api):
    status, _ = api.handle("POST", "/settings", {}, {"values": {"joystick_binding": None}})
    assert status == 200 and "joystick_binding" not in api.store["cfg"]


def test_validate_does_not_save(api):
    status, data = api.handle("POST", "/settings/validate", {}, {"values": {"hotkey": "x"}})
    assert status == 200 and data["problems"] == [] and data["warnings"]
    assert api.store["cfg"]["hotkey"] == "page_up"


def test_reset_cost_requires_confirmation(api, monkeypatch):
    import core.usage as usage
    calls = []
    monkeypatch.setattr(usage, "reset", lambda: calls.append(1))
    assert api.handle("POST", "/settings/action/reset_cost", {}, {})[0] == 400
    assert api.handle("POST", "/settings/action/reset_cost", {}, {"confirm": True})[0] == 200
    assert calls == [1]


def test_passphrase_never_leaves_and_cannot_be_written(api):
    secret = _CFG["telemetry_passphrase"]
    bodies = [api.handle("GET", "/settings", {}, None),
              api.handle("POST", "/settings", {}, {"values": {"font_size": 11}}),
              api.handle("POST", "/settings/validate", {}, {"values": {"font_size": 11}})]
    assert [status for status, _ in bodies] == [200, 200, 200]
    # une sauvegarde normale conserve la phrase
    assert api.store["cfg"]["telemetry_passphrase"] == secret
    assert api.store["applied"][-1]["telemetry_passphrase"] == secret
    for route in ("/settings", "/settings/validate"):
        status, data = api.handle("POST", route, {}, {"values": {"telemetry_passphrase": "pirate",
                                                                 "font_size": 13}})
        bodies.append((status, data))
        assert any("uniquement" in p for p in data["problems"])
    assert bodies[-2][0] == 400
    assert api.store["cfg"]["telemetry_passphrase"] == secret and api.store["cfg"]["font_size"] == 11
    for _, data in bodies:
        dumped = json.dumps(data, ensure_ascii=False)
        assert secret not in dumped and "pirate" not in dumped
        assert "telemetry_passphrase" not in dumped


def test_threshold_bounds(api):
    ok = {"alert_hull_warn": 0, "alert_decoy_warn": 500, "alert_missile": False, "telemetry_port": 3000}
    assert api.handle("POST", "/settings", {}, {"values": ok})[0] == 200
    assert all(api.store["cfg"][k] == v for k, v in ok.items())
    for bad in ({"alert_hull_warn": 101}, {"alert_decoy_warn": 501}, {"alert_missile": 1},
                {"alert_h2_crit": -1}, {"telemetry_port": 80}):
        assert api.handle("POST", "/settings", {}, {"values": bad})[0] == 400, bad


def test_removed_keys_are_refused(api):
    for key in ("hud_vision_enabled", "tactical_advice_enabled"):
        assert api.handle("POST", "/settings", {}, {"values": {key: True}})[0] == 400
    for action in ("learning", "hud_debug"):
        assert api.handle("POST", f"/settings/action/{action}", {}, {"on": True})[0] == 404


def test_telemetry_test_uses_stored_port_and_passphrase(api, monkeypatch):
    calls = []

    def probe(port, passphrase, timeout=8.0):
        calls.append((port, passphrase))
        return False, "Jeu injoignable"

    monkeypatch.setattr(telemetry, "test_connection", probe)
    status, data = api.handle("POST", "/settings/action/test_telemetry", {},
                              {"port": 9999, "passphrase": "autre"})
    assert status == 200 and data == {"ok": False, "message": "Jeu injoignable"}
    assert calls == [(telemetry.DEFAULT_PORT, _CFG["telemetry_passphrase"])]


def test_telemetry_test_error_does_not_echo_the_passphrase(api, monkeypatch):
    def boom(port, passphrase, timeout=8.0):
        raise ValueError(f"metadata invalide: {passphrase}")

    monkeypatch.setattr(telemetry, "test_connection", boom)
    _, data = api.handle("POST", "/settings/action/test_telemetry", {}, {})
    assert data["ok"] is False and _CFG["telemetry_passphrase"] not in data["message"]


def test_telemetry_panel_goes_through_callback(api):
    assert api.handle("POST", "/settings/action/telemetry_panel", {}, {"on": True})[0] == 200
    assert api.handle("POST", "/settings/action/telemetry_panel", {}, {"on": False})[0] == 200
    assert api.handle("POST", "/settings/action/telemetry_panel", {}, {})[0] == 400
    assert api.store["panel"] == [True, False]


def test_key_capture_flow(api, monkeypatch):
    captured = {}
    monkeypatch.setattr(hk, "is_running", lambda: True)
    monkeypatch.setattr(hk, "capture_next_key", lambda cb: captured.__setitem__("cb", cb))
    monkeypatch.setattr(hk, "cancel_capture", lambda: None)
    assert api.handle("POST", "/settings/action/capture_key", {}, {"target": "hotkey"})[0] == 200
    assert api.handle("GET", "/settings/capture", {}, None)[1]["state"] == "waiting"
    captured["cb"]("f13")                                  # thread pynput
    st = api.handle("GET", "/settings/capture", {}, None)[1]
    assert st == {"state": "done", "target": "hotkey", "value": "f13"}


def test_key_capture_escape_cancels_and_timeout(api, monkeypatch):
    captured = {}
    monkeypatch.setattr(hk, "is_running", lambda: True)
    monkeypatch.setattr(hk, "capture_next_key", lambda cb: captured.__setitem__("cb", cb))
    monkeypatch.setattr(hk, "cancel_capture", lambda: None)
    api.handle("POST", "/settings/action/capture_key", {}, {"target": "hotkey"})
    captured["cb"]("esc")
    assert api.handle("GET", "/settings/capture", {}, None)[1]["state"] == "cancelled"
    api.handle("POST", "/settings/action/capture_key", {}, {"target": "capture_hotkey"})
    api._capture["started"] -= sapi.CAPTURE_TIMEOUT_S + 1
    assert api.handle("GET", "/settings/capture", {}, None)[1]["state"] == "timeout"


def test_capture_refused_when_hotkeys_stopped(api, monkeypatch):
    monkeypatch.setattr(hk, "is_running", lambda: False)
    assert api.handle("POST", "/settings/action/capture_key", {}, {"target": "hotkey"})[0] == 409


def test_notice_and_cost_endpoints(api):
    status, data = api.handle("GET", "/settings/notice", {}, None)
    assert status == 200 and any(s["anchor"] == "telemetrie" for s in data["sections"])
    status, data = api.handle("GET", "/settings/cost", {}, None)
    assert status == 200 and "groq" in data and "claude_prices" in data


def test_unknown_route_404(api):
    assert api.handle("GET", "/settings/nope", {}, None)[0] == 404
    assert api.handle("POST", "/settings/action/self_destruct", {}, {})[0] == 404
