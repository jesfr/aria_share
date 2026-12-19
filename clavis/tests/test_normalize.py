from clavis.core.models import HidEvent
from clavis.core.normalize import control_code, device_key, normalize


def _event(**overrides) -> HidEvent:
    base = dict(
        ts=1757400000.0,
        device_path="hdevice-1",
        vendor_id=0x231D,
        product_id=0x0200,
        usage_page=0x01,
        usage=34,
        kind="button",
        index=34,
        value=1,
        direction=None,
    )
    base.update(overrides)
    return HidEvent(**base)


def test_device_key_is_vendor_product_hex() -> None:
    assert device_key(_event()) == "231d_0200"


def test_button_control_code() -> None:
    assert control_code(_event(kind="button", index=34)) == "btn34"


def test_hat_control_code_with_direction() -> None:
    event = _event(kind="hat", index=1, direction="upright")
    assert control_code(event) == "hat1_upright"


def test_hat_control_code_without_direction_is_center() -> None:
    event = _event(kind="hat", index=1, direction=None)
    assert control_code(event) == "hat1_center"


def test_axis_control_code_uses_canonical_name() -> None:
    event = _event(kind="axis", index=0x33, direction=None)  # Rx
    assert control_code(event) == "rotx"


def test_axis_control_code_falls_back_for_unknown_usage() -> None:
    event = _event(kind="axis", index=0x99, direction=None)
    assert control_code(event) == "axis153"


def test_normalize_button_press() -> None:
    control_event = normalize(_event(kind="button", index=34, value=1))
    assert control_event.pressed is True
    assert control_event.code == "btn34"
    assert control_event.device_key == "231d_0200"


def test_normalize_button_release() -> None:
    control_event = normalize(_event(kind="button", index=34, value=0))
    assert control_event.pressed is False


def test_normalize_axis_is_always_pressed_true() -> None:
    control_event = normalize(_event(kind="axis", index=0x30, value=12345))
    assert control_event.pressed is True
