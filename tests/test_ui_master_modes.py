from pathlib import Path
import pytest


def test_overlay_flight_mode_badges_defined():
    """Vérifie que l'overlay définit bien les badges graphiques pour les Master Modes."""
    from ui.overlay import _FLIGHT_MODE_BADGES

    expected_modes = ["sol", "nav", "scm", "furtif", "quantum", "vaisseau", "inconnu"]
    for mode in expected_modes:
        assert mode in _FLIGHT_MODE_BADGES, f"Mode {mode} manquant dans _FLIGHT_MODE_BADGES"
        label, fg_col, bg_col, border_col = _FLIGHT_MODE_BADGES[mode]
        assert isinstance(label, str) and len(label) > 0
        assert fg_col.isValid()
        assert bg_col.isValid()
        assert border_col.isValid()


def _widget(name="index.html"):
    return Path("xeneon_widget", name).read_text(encoding="utf-8")


def test_xeneon_widget_master_modes_integration():
    """Modes et zones donnés par la télémétrie (v2), plus aucun vestige de la lecture d'écran."""
    html = _widget()

    for mode in ["sol", "nav", "scm", "furtif", "quantum", "vaisseau", "inconnu"]:
        assert f"{mode}:" in html, mode

    for zone, group in [("Boucliers", "Boucliers"), ("Coque", "Coque"), ("Decoy", "Contremesures"),
                        ("Noise", "Contremesures"), ("Vitesse", "Navigation"),
                        ("Destination", "Navigation"), ("Santé", "Pilote"), ("Contrat", "Pilote")]:
        assert f"'{zone}': '{group}'" in html, zone

    for svg_id in ["mfdCorners", "mfdDecoyBox", "mfdNoiseBox", "mfdSpeedBox", "mfdEtaBox",
                   "mfdDestBox", "mfdH2Box", "mfdQtBox", "mfdMissile", "teleBanner", "missileBanner"]:
        assert f'id="{svg_id}"' in html, svg_id

    for gone in ["mfdAmmo", "Munitions", "Missiles", "Coque avant", "scm_gun", "nav_qt",
                 "toggle_flight_mode", "raw_alert_zones", "frames/latest", "hud_vision", "hud_debug",
                 "mfdDebugText"]:
        assert gone not in html, gone


def test_xeneon_widget_rings_and_modules():
    """Boucliers à 4, 2 faces ou en bulle ; coque en un seul anneau."""
    html = _widget()

    for sid in ["shieldAv", "shieldDrt", "shieldAr", "shieldGch", "shieldBulle", "hullRing"]:
        assert f'id="{sid}"' in html
    assert "'125.2 460'" in html   # arc d'une face sur 4
    assert "'269.8 309'" in html   # arc d'une face sur 2
    for gone in ["hullAv", "hullDrt", "hullAr", "hullGch"]:
        assert gone not in html

    # Anneau veille/écoute continu (pas de dasharray partiel)
    assert '<circle id="mfdCoreRing" r="28" fill="none" stroke="#2fb86a" stroke-width="2.5" />' in html
    assert 'width="80" height="70"' in html
    assert 'font-size="24"' in html


def test_xeneon_css_master_modes_classes():
    """Classes CSS des badges de mode, des bandeaux et des groupes actifs."""
    css = _widget("styles/style.css")

    for mode in ["sol", "nav", "scm", "furtif", "quantum", "vaisseau", "inconnu"]:
        assert f".badge.mode-{mode}" in css
    for state in ["connecting", "waiting", "unreachable", "refused"]:
        assert f".tele-banner.state-{state}" in css
    for cls in [".missile-banner", ".hud-group.active-group-combat", ".hud-group.active-group-nav-qt",
                ".hud-group.active-group-nav "]:
        assert cls in css


def test_xeneon_settings_pages_v2():
    """Pages Télémétrie et Alertes : chaque réglage v2 a sa commande."""
    html = _widget()
    assert "['telemetry', 'Télémétrie'" in html
    assert "['alerts', 'Alertes'" in html
    assert "['hud'," not in html
    for key in ["telemetry_enabled", "telemetry_port", "alert_decoy_warn", "alert_noise_warn",
                "alert_health_warn", "alert_oxygen_warn", "alert_missile", "test_telemetry",
                "telemetry_panel"]:
        assert key in html, key
    for base in ["shields", "hull", "h2", "qt"]:
        assert f"'{base}')" in html
    # La phrase de passe ne se saisit jamais sur l'écran
    assert "telemetry_passphrase" not in html
