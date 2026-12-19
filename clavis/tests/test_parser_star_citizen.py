"""Non-régression sur l'échantillon réel déposé dans samples/star_citizen/ (§5.1).

Méthode imposée par la spec : le test vérifie le nombre de bindings + 3 bindings
connus vérifiés à la main, avant que le parser n'ait le droit d'être considéré fiable.
"""

from pathlib import Path

import pytest

from clavis.parsers import star_citizen

SAMPLE = Path(__file__).parent.parent / "samples" / "star_citizen" / "layout_410_exported.xml"

pytestmark = pytest.mark.skipif(not SAMPLE.exists(), reason="échantillon réel non déposé (samples/star_citizen/)")


def _profile():
    return star_citizen.load(SAMPLE)


def _find(profile, action_id, device_key=None, kind=None, index=None):
    for b in profile.bindings:
        if b.action_id != action_id:
            continue
        if device_key is not None and b.control.device_key != device_key:
            continue
        if kind is not None and b.control.kind != kind:
            continue
        if index is not None and b.control.index != index:
            continue
        return b
    return None


def test_devices_resolved_from_guid() -> None:
    profile = _profile()
    assert profile.devices["js1"].device_key == "3344_0196"
    assert profile.devices["js2"].device_key == "231d_0138"
    assert profile.devices["js3"].device_key == "3344_03f5"


def test_expected_binding_count() -> None:
    profile = _profile()
    assert len(profile.bindings) == 115


def test_known_binding_atc_request_button() -> None:
    profile = _profile()
    binding = _find(profile, "v_atc_request")
    assert binding is not None
    assert binding.control.device_key == "231d_0138"
    assert binding.control.kind == "button"
    assert binding.control.index == 33


def test_known_binding_flightready_button() -> None:
    profile = _profile()
    binding = _find(profile, "v_flightready")
    assert binding is not None
    assert binding.control.device_key == "3344_0196"
    assert binding.control.kind == "button"
    assert binding.control.index == 1


def test_known_binding_pitch_axis() -> None:
    profile = _profile()
    binding = _find(profile, "v_pitch")
    assert binding is not None
    assert binding.control.device_key == "3344_03f5"
    assert binding.control.kind == "axis"
    assert binding.control.index == 0x31  # "y"


def test_unbound_action_produces_no_binding() -> None:
    profile = _profile()
    # v_set_mining_mode n'a qu'un rebind "js2_ " (vide) dans l'échantillon
    assert _find(profile, "v_set_mining_mode") is None


def test_keyboard_only_action_produces_no_binding() -> None:
    profile = _profile()
    # v_toggle_salvage_mode n'a qu'un rebind clavier (kb1_v)
    assert _find(profile, "v_toggle_salvage_mode") is None
