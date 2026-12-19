import time

from clavis.core.models import ControlEvent
from clavis.lights import HomeAssistantBridge, LightEffect, LightsConfig, control_key


def _event(**overrides) -> ControlEvent:
    base = dict(
        ts=1757400000.0,
        device_key="231d_0138",
        device_label=None,
        vendor_id=0x231D,
        product_id=0x0138,
        kind="button",
        index=9,
        direction=None,
        code="btn9",
        pressed=True,
    )
    base.update(overrides)
    return ControlEvent(**base)


def _config(tmp_path, **overrides) -> LightsConfig:
    config = LightsConfig(tmp_path / "lights.json")
    config.webhook_url = "http://192.168.1.50/api/webhook/test"
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url: str, payload: dict) -> None:
        self.calls.append((url, payload))


# --- LightEffect.to_payload --------------------------------------------------


def test_payload_includes_only_relevant_fields() -> None:
    effect = LightEffect(action="allumer", couleur=[255, 180, 90], luminosite=70)
    assert effect.to_payload() == {"action": "allumer", "couleur": [255, 180, 90], "luminosite": 70}


def test_payload_clignoter_includes_fois_and_vitesse() -> None:
    effect = LightEffect(action="clignoter", couleur=[255, 0, 0], fois=4, vitesse=250)
    payload = effect.to_payload()
    assert payload == {"action": "clignoter", "couleur": [255, 0, 0], "fois": 4, "vitesse": 250}


def test_payload_fois_omitted_for_non_clignoter_action() -> None:
    effect = LightEffect(action="allumer", fois=4)
    assert "fois" not in effect.to_payload()


def test_payload_action_override_for_hold_start() -> None:
    effect = LightEffect(action="clignoter_hold", couleur=[255, 90, 0], vitesse=120)
    payload = effect.to_payload("clignoter_debut")
    assert payload == {"action": "clignoter_debut", "couleur": [255, 90, 0], "vitesse": 120}


def test_payload_lumieres_only_when_set() -> None:
    assert "lumieres" not in LightEffect(action="eteindre").to_payload()
    effect = LightEffect(action="eteindre", lumieres=["1a_1", "1b_2"])
    assert effect.to_payload()["lumieres"] == ["1a_1", "1b_2"]


# --- LightsConfig persistence --------------------------------------------------


def test_config_roundtrips(tmp_path) -> None:
    path = tmp_path / "lights.json"
    config = LightsConfig(path)
    config.webhook_url = "http://192.168.1.50/api/webhook/x"
    config.set_binding("231d_0138:button:9:", LightEffect(action="allumer", luminosite=70))

    reloaded = LightsConfig(path)
    assert reloaded.webhook_url == "http://192.168.1.50/api/webhook/x"
    assert reloaded.bindings["231d_0138:button:9:"] == LightEffect(action="allumer", luminosite=70)


def test_config_set_binding_none_removes_it(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding("k", LightEffect(action="eteindre"))
    assert "k" in config.bindings
    config.set_binding("k", None)
    assert "k" not in config.bindings


def test_control_key_format() -> None:
    assert control_key("231d_0138", "button", 9, None) == "231d_0138:button:9:"
    assert control_key("231d_0138", "hat", 1, "up") == "231d_0138:hat:1:up"


# --- HomeAssistantBridge: debounce, hold, master toggle ------------------------


def test_press_with_no_binding_sends_nothing(tmp_path) -> None:
    config = _config(tmp_path)
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)
    bridge.handle_press(_event())
    assert recorder.calls == []


def test_press_sends_configured_effect(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(control_key("231d_0138", "button", 9, None), LightEffect(action="basculer"))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())

    assert len(recorder.calls) == 1
    assert recorder.calls[0][1] == {"action": "basculer"}


def test_debounce_ignores_second_press_within_150ms(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(control_key("231d_0138", "button", 9, None), LightEffect(action="basculer"))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())
    bridge.handle_press(_event())  # immédiat : doit être ignoré

    assert len(recorder.calls) == 1


def test_debounce_allows_press_after_150ms(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(control_key("231d_0138", "button", 9, None), LightEffect(action="basculer"))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())
    time.sleep(0.16)
    bridge.handle_press(_event())

    assert len(recorder.calls) == 2


def test_disabled_master_toggle_suppresses_everything(tmp_path) -> None:
    config = _config(tmp_path, enabled=False)
    config.set_binding(control_key("231d_0138", "button", 9, None), LightEffect(action="basculer"))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())

    assert recorder.calls == []


def test_clignoter_hold_sends_debut_once_then_fin_on_release(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 9, None),
        LightEffect(action="clignoter_hold", couleur=[255, 90, 0], vitesse=120),
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event(pressed=True))
    bridge.handle_press(_event(pressed=True))  # répété pendant le maintien : ignoré
    bridge.handle_release(_event(pressed=False))

    assert len(recorder.calls) == 2
    assert recorder.calls[0][1] == {"action": "clignoter_debut", "couleur": [255, 90, 0], "vitesse": 120}
    assert recorder.calls[1][1] == {"action": "clignoter_fin"}


def test_release_without_prior_hold_sends_nothing(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(control_key("231d_0138", "button", 9, None), LightEffect(action="basculer"))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_release(_event(pressed=False))

    assert recorder.calls == []


def test_axis_events_are_ignored(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(control_key("231d_0138", "axis", 0x33, None), LightEffect(action="basculer"))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event(kind="axis", index=0x33, code="rotx"))

    assert recorder.calls == []


def test_emergency_stop_sends_fin_for_all_holding_keys(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 9, None), LightEffect(action="clignoter_hold", vitesse=120)
    )
    config.set_binding(
        control_key("231d_0138", "button", 10, None), LightEffect(action="clignoter_hold", vitesse=120)
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event(index=9))
    bridge.handle_press(_event(index=10))
    recorder.calls.clear()

    bridge.emergency_stop()

    assert len(recorder.calls) == 2
    assert all(call[1] == {"action": "clignoter_fin"} for call in recorder.calls)


def test_no_webhook_url_sends_nothing(tmp_path) -> None:
    config = LightsConfig(tmp_path / "lights.json")  # pas d'URL configurée
    config.set_binding(control_key("231d_0138", "button", 9, None), LightEffect(action="basculer"))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())

    assert recorder.calls == []


def test_set_game_active_sends_debut_then_fin(tmp_path) -> None:
    config = _config(tmp_path, game_mode_couleur=[0, 120, 255], game_mode_luminosite=35)
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.set_game_active(True)
    bridge.set_game_active(True)  # répété : ignoré (déjà actif)
    bridge.set_game_active(False)

    assert len(recorder.calls) == 2
    assert recorder.calls[0][1] == {
        "action": "jeu_debut",
        "jeu": "Star Citizen",
        "couleur": [0, 120, 255],
        "luminosite": 35,
    }
    assert recorder.calls[1][1] == {"action": "jeu_fin"}


# --- allumer_timer : allumer puis éteindre après "duree" secondes -----------


def test_allumer_timer_sends_allumer_then_eteindre_after_duree(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 9, None),
        LightEffect(action="allumer_timer", couleur=[255, 180, 90], luminosite=70, duree=0.2, lumieres=["1a_1"]),
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())

    assert len(recorder.calls) == 2
    assert recorder.calls[0][1] == {
        "action": "allumer",
        "couleur": [255, 180, 90],
        "luminosite": 70,
        "lumieres": ["1a_1"],
    }
    assert recorder.calls[1][1] == {"action": "eteindre", "lumieres": ["1a_1"]}


def test_allumer_timer_without_lumieres_turns_off_everything(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 9, None), LightEffect(action="allumer_timer", duree=0.1)
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())

    assert recorder.calls[1][1] == {"action": "eteindre"}


# --- sequence : chenillard, une lumière après l'autre ------------------------


def test_sequence_cycles_through_lights_in_order(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 9, None),
        LightEffect(action="sequence", couleur=[0, 255, 0], vitesse=50, lumieres=["1a_1", "1a_2", "1a_3"]),
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())

    actions = [call[1] for call in recorder.calls]
    assert actions == [
        {"action": "allumer", "lumieres": ["1a_1"], "couleur": [0, 255, 0]},
        {"action": "eteindre", "lumieres": ["1a_1"]},
        {"action": "allumer", "lumieres": ["1a_2"], "couleur": [0, 255, 0]},
        {"action": "eteindre", "lumieres": ["1a_2"]},
        {"action": "allumer", "lumieres": ["1a_3"], "couleur": [0, 255, 0]},
        {"action": "eteindre", "lumieres": ["1a_3"]},
    ]


def test_sequence_without_lights_sends_nothing(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(control_key("231d_0138", "button", 9, None), LightEffect(action="sequence", vitesse=50))
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())

    assert recorder.calls == []


def test_sequence_respects_debounce(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 9, None),
        LightEffect(action="sequence", vitesse=10, lumieres=["1a_1"]),
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event())
    first_count = len(recorder.calls)
    bridge.handle_press(_event())  # immédiat : anti-rebond

    assert len(recorder.calls) == first_count


# --- clignoter_hold + éteindre_fin ---------------------------------------------


def test_hold_with_eteindre_fin_turns_lights_off_after_release(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("clavis.lights.FIN_OFF_DELAY_S", 0.0)
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 4, None),
        LightEffect(action="clignoter_hold", vitesse=100, lumieres=["1a_1", "1a_2"], eteindre_fin=True),
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event(index=4))
    bridge.handle_release(_event(index=4, pressed=False))

    actions = [call[1] for call in recorder.calls]
    assert actions == [
        {"action": "clignoter_debut", "vitesse": 100, "lumieres": ["1a_1", "1a_2"]},
        {"action": "clignoter_fin"},
        {"action": "eteindre", "lumieres": ["1a_1", "1a_2"]},
    ]


def test_hold_without_eteindre_fin_only_sends_fin(tmp_path) -> None:
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 4, None), LightEffect(action="clignoter_hold", vitesse=100)
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event(index=4))
    bridge.handle_release(_event(index=4, pressed=False))

    assert [call[1]["action"] for call in recorder.calls] == ["clignoter_debut", "clignoter_fin"]


def test_emergency_stop_also_turns_off_when_eteindre_fin(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("clavis.lights.FIN_OFF_DELAY_S", 0.0)
    config = _config(tmp_path)
    config.set_binding(
        control_key("231d_0138", "button", 4, None),
        LightEffect(action="clignoter_hold", vitesse=100, eteindre_fin=True),
    )
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)

    bridge.handle_press(_event(index=4))
    recorder.calls.clear()
    bridge.emergency_stop()

    assert [call[1]["action"] for call in recorder.calls] == ["clignoter_fin", "eteindre"]
