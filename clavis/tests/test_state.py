from clavis.core.models import ControlEvent
from clavis.core.state import AxisActivationDetector, Debouncer


def _control_event(**overrides) -> ControlEvent:
    base = dict(
        ts=1757400000.0,
        device_key="231d_0200",
        device_label=None,
        vendor_id=0x231D,
        product_id=0x0200,
        kind="button",
        index=34,
        direction=None,
        code="btn34",
        pressed=True,
    )
    base.update(overrides)
    return ControlEvent(**base)


def test_first_press_is_emitted() -> None:
    debouncer = Debouncer()
    assert debouncer.should_emit(_control_event(pressed=True)) is True


def test_repeated_identical_state_is_suppressed() -> None:
    debouncer = Debouncer()
    debouncer.should_emit(_control_event(pressed=True))
    assert debouncer.should_emit(_control_event(pressed=True)) is False


def test_state_transition_is_emitted() -> None:
    debouncer = Debouncer()
    debouncer.should_emit(_control_event(pressed=True))
    assert debouncer.should_emit(_control_event(pressed=False)) is True


def test_axis_first_value_is_emitted() -> None:
    debouncer = Debouncer()
    event = _control_event(kind="axis", code="x", pressed=True)
    assert debouncer.should_emit(event, value=2048) is True


def test_axis_unchanged_value_is_suppressed() -> None:
    debouncer = Debouncer()
    event = _control_event(kind="axis", code="x", pressed=True)
    debouncer.should_emit(event, value=2048)
    assert debouncer.should_emit(event, value=2048) is False


def test_axis_changed_value_is_emitted() -> None:
    debouncer = Debouncer()
    event = _control_event(kind="axis", code="x", pressed=True)
    debouncer.should_emit(event, value=2048)
    assert debouncer.should_emit(event, value=2049) is True


def test_debounce_is_scoped_per_device_and_code() -> None:
    debouncer = Debouncer()
    debouncer.should_emit(_control_event(device_key="dev1", code="btn1", pressed=True))
    # même code sur un autre device : pas de suppression croisée
    assert debouncer.should_emit(_control_event(device_key="dev2", code="btn1", pressed=True)) is True


def test_axis_activation_unknown_range_never_triggers() -> None:
    detector = AxisActivationDetector()
    assert detector.should_trigger("dev1", "rotz", 4000, None, None) is False


def test_axis_activation_within_deadzone_does_not_trigger() -> None:
    detector = AxisActivationDetector(deadzone_ratio=0.08)
    # centre = 2048, plage 0..4095 -> zone morte = ~328 autour du centre
    assert detector.should_trigger("dev1", "rotz", 2100, 0, 4095) is False


def test_axis_activation_crossing_deadzone_triggers_once() -> None:
    detector = AxisActivationDetector(deadzone_ratio=0.08)
    assert detector.should_trigger("dev1", "rotz", 4000, 0, 4095) is True
    # reste engagé : pas de second déclenchement tant qu'il ne revient pas au repos
    assert detector.should_trigger("dev1", "rotz", 3900, 0, 4095) is False


def test_axis_activation_retriggers_after_returning_to_rest() -> None:
    detector = AxisActivationDetector(deadzone_ratio=0.08)
    detector.should_trigger("dev1", "rotz", 4000, 0, 4095)
    detector.should_trigger("dev1", "rotz", 2048, 0, 4095)  # retour au repos
    assert detector.should_trigger("dev1", "rotz", 4000, 0, 4095) is True


def test_axis_activation_is_scoped_per_device_and_code() -> None:
    detector = AxisActivationDetector(deadzone_ratio=0.08)
    detector.should_trigger("dev1", "rotz", 4000, 0, 4095)
    assert detector.should_trigger("dev2", "rotz", 4000, 0, 4095) is True
