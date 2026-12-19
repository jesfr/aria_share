"""
Session AQ -- refonte de ui/settings_dialog.py (navigation laterale + pages).

Verifie via QT_QPA_PLATFORM=offscreen, toutes les dependances disque/materiel
remplacees (config, joysticks, telemetrie, stats d'usage...) : aucun fichier
reel n'est lu ni ecrit.
"""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

import core.config as config
import core.hotkey as hk
import core.profile as profile
import core.sc_bindings as scb
import core.self_destruct as self_destruct
import core.telemetry as telemetry
import core.xeneon_bridge as xb
import ui.settings_dialog as sd

_CFG = {
    "hotkey": "page_up", "capture_hotkey": "page_down", "capture_monitor": 1,
    "screenshot_folder": "C:\\nexistepas", "gamelog_path": "C:\\nexistepas\\Game.log",
    "tts_engine": "auto", "font_size": 8, "overlay_fade_seconds": 30,
    "local_whisper_prefilter": False, "xeneon_bridge_enabled": True,
    "xeneon_bridge_port": 8765, "joystick_binding": {"joy": 1, "button": 30},
}


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def dlg(monkeypatch):
    saved = []
    store = dict(_CFG)

    def save(cfg):
        saved.append(dict(cfg))
        store.clear()
        store.update(cfg)

    monkeypatch.setattr(config, "load", lambda: dict(store))
    monkeypatch.setattr(config, "save", save)
    monkeypatch.setattr(self_destruct, "current_ship_name", lambda: "Polaris")
    monkeypatch.setattr(telemetry, "get_status",
                        lambda: {"state": "unreachable", "message": "Jeu injoignable"})
    monkeypatch.setattr(sd, "list_joysticks", lambda: ["0: Pedales", "1: Throttle"])
    monkeypatch.setattr(sd, "get_stats", lambda: {
        "input_tokens": 10, "output_tokens": 1, "cost_usd": 8.0, "since": None,
        "sources": {"hud_vision": {"input_tokens": 9, "output_tokens": 1, "cost_usd": 7.6},
                    "chat": {"input_tokens": 1, "output_tokens": 0, "cost_usd": 0.4,
                             "calls": 3, "cache_read_tokens": 5, "cache_write_tokens": 2}},
        "groq": {"calls": 12, "audio_seconds": 40.0, "billed_seconds": 120.0, "cost_usd": 0.5},
        "total_usd": 8.5})
    monkeypatch.setattr(hk, "is_running", lambda: False)
    monkeypatch.setattr(scb, "load_bindings", lambda: {})
    monkeypatch.setattr(scb, "load_keywords", lambda: {})
    monkeypatch.setattr(profile, "load", lambda: {})
    monkeypatch.setattr(xb, "is_running", lambda: False)
    d = sd.SettingsDialog(on_save=lambda cfg: None)
    d._saved = saved
    d._store = store
    yield d
    d.close()


def test_opens_with_all_pages(dlg):
    assert dlg._stack.count() == len(sd.SettingsDialog.PAGES)
    assert dlg._joy_combo.currentData() == 1 and dlg._joy_btn_spin.value() == 30


def test_every_page_is_visible_in_the_side_bar_at_minimum_size(dlg, qapp):
    dlg.resize(dlg.minimumSize())
    dlg.show()
    qapp.processEvents()
    nav = dlg._nav
    last = nav.visualItemRect(nav.item(nav.count() - 1))
    assert last.bottom() <= nav.viewport().height(), (last, nav.viewport().height())


def test_save_disabled_until_something_changes(dlg):
    assert not dlg._save_btn.isEnabled()
    dlg._font_slider.setValue(10)
    assert dlg._save_btn.isEnabled()
    dlg._font_slider.setValue(8)
    assert not dlg._save_btn.isEnabled()


def test_same_key_for_voice_and_capture_blocks_save(dlg):
    dlg._key_captured.emit("capture_hotkey", "page_up")
    assert dlg._cap_key_edit.value() == "page_up"
    assert not dlg._save_btn.isEnabled()
    assert "Même touche" in dlg._problem_lbl.text()


def test_unknown_key_blocks_save(dlg):
    dlg._key_captured.emit("hotkey", "<65437>")
    assert not dlg._save_btn.isEnabled()


def test_single_letter_key_is_only_a_warning(dlg):
    dlg._key_captured.emit("hotkey", "x")
    assert dlg._save_btn.isEnabled()
    assert "texte" in dlg._problem_lbl.text()


def test_save_writes_changed_values_and_drops_empty_joystick(dlg):
    dlg._telemetry_chk.setChecked(False)
    dlg._joy_combo.setCurrentIndex(0)   # — Aucun —
    dlg._save()
    cfg = dlg._saved[-1]
    assert cfg["telemetry_enabled"] is False
    assert "joystick_binding" not in cfg
    assert cfg["hotkey"] == "page_up"


def test_button_capture_selects_joystick(dlg):
    dlg._capture_target = "joystick"
    dlg._button_captured.emit(0, 12)
    assert dlg._joy_combo.currentData() == 0 and dlg._joy_btn_spin.value() == 12


def test_secondary_button_capture_selects_joystick_2(dlg):
    dlg._capture_target = "joystick_2"
    dlg._button_captured.emit(1, 15)
    assert dlg._joy_combo_2.currentData() == 1 and dlg._joy_btn_spin_2.value() == 15


def test_save_writes_secondary_joystick_binding(dlg):
    dlg._joy_combo_2.setCurrentIndex(dlg._joy_combo_2.findData(1))
    dlg._joy_btn_spin_2.setValue(4)
    dlg._save()
    cfg = dlg._saved[-1]
    assert cfg["joystick_binding_2"] == {"joy": 1, "button": 4}


def test_cost_rows_sorted_by_cost_with_share(dlg):
    title, price = dlg._cost_items[0]
    assert title.text() == "Vision HUD (v1)"
    assert "95 %" in price.text()
    assert "Vision HUD" in dlg._kpi_sub["claude"].text()
    assert dlg._kpi["claude"].text() == "8,00 $"
    assert dlg._kpi["total"].text() == "8,50 $"      # Claude 8 + Groq 0,50
    assert dlg._kpi["groq"].text() == "0,50 $"
    assert dlg._groq_calls.text() == "12"
    assert dlg._groq_billed.text().startswith("2,0 min")


def test_thresholds_default_to_telemetry_values_and_are_saved(dlg):
    for name, spin in dlg._alert_spins.items():
        assert spin.value() == telemetry.DEFAULT_THRESHOLDS[name], name
    assert set(dlg._alert_spins) | {"missile"} == set(telemetry.DEFAULT_THRESHOLDS)
    assert dlg._missile_chk.isChecked()
    assert dlg._alert_spins["hull_warn"].maximum() == 100
    assert dlg._alert_spins["decoy_warn"].maximum() == 500
    dlg._alert_spins["shields_warn"].setValue(60)
    dlg._alert_spins["noise_warn"].setValue(0)
    dlg._missile_chk.setChecked(False)
    assert dlg._alert_spins["noise_warn"].text() == "Désactivée"
    dlg._save()
    cfg = dlg._saved[-1]
    assert cfg["alert_shields_warn"] == 60 and cfg["alert_noise_warn"] == 0
    assert cfg["alert_missile"] is False


def test_critical_above_warning_is_only_a_warning(dlg):
    dlg._alert_spins["hull_crit"].setValue(90)
    assert dlg._save_btn.isEnabled()
    assert "Coque" in dlg._problem_lbl.text()


def test_passphrase_is_masked_and_saved(dlg):
    from PyQt6.QtWidgets import QLineEdit
    assert dlg._passphrase_edit.echoMode() == QLineEdit.EchoMode.Password
    dlg._passphrase_show.click()
    assert dlg._passphrase_edit.echoMode() == QLineEdit.EchoMode.Normal
    dlg._passphrase_show.click()
    assert dlg._passphrase_edit.echoMode() == QLineEdit.EchoMode.Password
    dlg._passphrase_edit.setText("  ma-phrase  ")
    dlg._save()
    assert dlg._saved[-1]["telemetry_passphrase"] == "ma-phrase"
    assert dlg._saved[-1]["telemetry_port"] == telemetry.DEFAULT_PORT


def test_passphrase_with_unsupported_character_blocks_save(dlg):
    dlg._passphrase_edit.setText("secret\u00e9")
    assert not dlg._save_btn.isEnabled()
    assert "secret" not in dlg._problem_lbl.text()


def test_telemetry_status_and_test_button(dlg, qapp, monkeypatch):
    assert "Injoignable" in dlg._telemetry_chip.text()
    assert dlg._telemetry_status.text() == "Jeu injoignable"
    calls = []

    def probe(port, passphrase, timeout=8.0):
        calls.append((port, passphrase))
        return True, "Connecté au jeu"

    monkeypatch.setattr(telemetry, "test_connection", probe)
    dlg._passphrase_edit.setText("abc")
    dlg._telemetry_test_btn.click()
    for _ in range(200):
        qapp.processEvents()
        if dlg._telemetry_test_btn.isEnabled():
            break
        time.sleep(0.01)
    assert calls == [(telemetry.DEFAULT_PORT, "abc")]
    assert dlg._telemetry_result.text() == "✓ Connecté au jeu"
    assert dlg._saved == []          # tester n'enregistre rien


def test_status_timer_runs_only_while_open(dlg, qapp):
    dlg.show()
    assert dlg._status_timer.isActive()
    dlg.reject()
    assert not dlg._status_timer.isActive()


def test_telemetry_panel_toggle_uses_the_overlay(dlg, qapp):
    from PyQt6.QtWidgets import QWidget

    class Overlay(QWidget):
        visible = True

        def __init__(self):
            super().__init__()
            self.calls = []

        def set_telemetry_panel(self, on):
            self.calls.append(on)
            self.visible = on

        def telemetry_panel_visible(self):
            return self.visible

    assert not dlg._panel_chk.isEnabled()      # sans overlay
    overlay = Overlay()
    d = sd.SettingsDialog(overlay)
    assert d._panel_chk.isEnabled() and d._panel_chk.isChecked() and overlay.calls == []
    d._panel_chk.click()
    assert overlay.calls == [False]
    overlay.visible = True                     # rouvert ailleurs
    d._refresh_telemetry_status()
    assert d._panel_chk.isChecked() and overlay.calls == [False]
    assert not d._save_btn.isEnabled()         # action immediate, pas un reglage
    d.close()


def test_self_destruct_duration_per_ship(dlg):
    assert dlg._sd_combo.currentText() == "Polaris"
    assert dlg._sd_spin.value() == 80 and not dlg._sd_reset_btn.isEnabled()
    dlg._sd_spin.setValue(45)
    assert self_destruct.list_durations() == {"Polaris": 45}
    assert dlg._sd_reset_btn.isEnabled()
    dlg._sd_combo.setEditText("Gladius")       # nom tape : aucune ecriture
    assert dlg._sd_spin.value() == 10 and self_destruct.list_durations() == {"Polaris": 45}
    dlg._sd_combo.setEditText("polaris")
    assert dlg._sd_spin.value() == 45
    dlg._sd_reset_btn.click()
    assert self_destruct.list_durations() == {} and dlg._sd_spin.value() == 80
    dlg._sd_combo.setEditText("")
    assert not dlg._sd_spin.isEnabled()


def test_enter_in_a_field_clicks_no_button(dlg):
    from PyQt6.QtWidgets import QPushButton
    assert not any(b.autoDefault() for b in dlg.findChildren(QPushButton))


def test_escape_cancels_key_capture(dlg):
    dlg._start_key_capture("hotkey")
    dlg._key_captured.emit("hotkey", "esc")
    assert dlg._key_edit.value() == "page_up"
    assert dlg._capture_target is None


def test_keycap_pretty_names():
    assert sd._pretty_key("page_up") == "Page ↑"
    assert sd._pretty_key("f13") == "F13"
    assert sd._pretty_key("x") == "X"
    assert sd._pretty_key("shift_r") == "Shift droit"


def test_overlay_parent_style_does_not_leak(dlg, qapp):
    """Regression : le style sans selecteur de l'overlay ("border: 1px solid
    #00c8ff") s'appliquait a tous les labels du dialog."""
    from PyQt6.QtWidgets import QWidget
    parent = QWidget()
    parent.setStyleSheet("background: #08121f; border: 1px solid #00c8ff; border-radius: 8px;")
    d = sd.SettingsDialog(parent)
    d.show()
    qapp.processEvents()
    lbl = d._problem_lbl
    img = lbl.grab().toImage()
    # coin haut-gauche du label : pas de bordure cyan heritee
    c = img.pixelColor(0, img.height() // 2)
    assert not (c.blue() > 200 and c.green() > 150 and c.red() < 60)
    d.close()


def test_starhead_tools_default_and_popup_choice(dlg, monkeypatch):
    import core.starhead as sh
    assert dlg._collect()["starhead_tools"] == list(sh.DEFAULT_TOOLS)
    assert "14 sur 17" in dlg._starhead_tools_lbl.text()
    assert not dlg._save_btn.isEnabled()

    popup = sd.StarHeadToolsDialog(dlg._starhead_tools, dlg)
    assert len(popup.switches) == 17
    assert popup.switches["sc_fps_item_info"].isChecked()
    assert not popup.switches["sc_search"].isChecked()
    popup.switches["sc_search"].setChecked(True)
    popup.switches["sc_mining"].setChecked(False)
    assert "14 sur 17" in popup._count.text()
    popup._reset_defaults()
    assert popup.selected() == sh.DEFAULT_TOOLS
    popup.switches["sc_search"].setChecked(True)
    chosen = popup.selected()
    popup.close()

    # meme effet que "Valider" dans la popup
    dlg._starhead_tools = chosen
    dlg._refresh_starhead_tools_label()
    dlg._refresh_state()
    assert "15 sur 17" in dlg._starhead_tools_lbl.text()
    assert dlg._save_btn.isEnabled()
    dlg._save()
    assert "sc_search" in dlg._saved[-1]["starhead_tools"]


def test_notice_page_describes_v2(dlg, qapp):
    from ui.notice_content import SECTIONS
    anchors = [a for a, _, _, _ in SECTIONS]
    assert {"telemetrie", "alertes", "questions", "limites", "prix", "projet"} <= set(anchors)
    text = " ".join(f"{title} {intro} " + " ".join(f"{n} {x}" for n, x in entries)
                    for _, title, intro, entries in SECTIONS)
    for expected in ("Game Telemetry", "mode NAV", "munitions des armes", "Claude ne reçoit jamais",
                     "non officiel", "captures d'écran"):
        assert expected in text, expected
    for gone in ("apprentissage", "Pipette", "OCR"):
        assert gone not in text, gone
    dlg.show()
    dlg._notice_jump("telemetrie")
    qapp.processEvents()
    assert dlg._nav.currentRow() == sd.SettingsDialog.PAGES.index("Notice")
    assert set(dlg._notice_anchors) == set(anchors)


def test_notice_question_examples_are_answered_locally():
    from core.telemetry import answers
    from ui.notice_content import QUESTION_EXAMPLES
    for _, examples in QUESTION_EXAMPLES:
        for question in examples:
            assert answers.topic_of(question), question


def test_telemetry_panel_rows_follow_zones(qapp):
    from ui.telemetry_panel import TelemetryPanel
    panel = TelemetryPanel()
    seen = []
    panel.visibility_changed.connect(seen.append)
    panel.show()
    panel.update_values([{"name": "Coque", "value": "80%"}, {"name": "Decoy", "value": "12"}],
                        "scm", "Connecté au jeu")
    assert list(panel._rows) == ["Coque", "Decoy"]
    assert panel._rows["Coque"].value_label.text() == "80%"
    assert panel._mode_label.text() == "SCM"
    height = panel.height()
    panel.update_values([{"name": "Santé", "value": "90%"}, {"name": "Coque", "value": "70%"}],
                        "sol", "Connecté au jeu")
    qapp.processEvents()
    assert set(panel._rows) == {"Santé", "Coque"}
    assert panel._rows_layout.indexOf(panel._rows["Santé"]) == 0
    assert panel._rows["Coque"].value_label.text() == "70%"
    panel.update_values([], "inconnu", "Jeu injoignable")
    qapp.processEvents()
    assert panel._rows == {} and panel._status_label.text() == "Jeu injoignable"
    assert panel.height() < height
    panel.close_button.click()
    assert not panel.isVisible() and seen == [True, False]
