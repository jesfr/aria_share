from fastapi.testclient import TestClient

from clavis.lights import HomeAssistantBridge, LightEffect, LightsConfig, control_key
from clavis.lights_api import build_lights_api


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url: str, payload: dict) -> None:
        self.calls.append((url, payload))


def _client(tmp_path):
    config = LightsConfig(tmp_path / "lights.json")
    config.webhook_url = "http://192.168.1.50/api/webhook/test"
    recorder = _Recorder()
    bridge = HomeAssistantBridge(config, use_executor=False, sender=recorder)
    app = build_lights_api(config, bridge)
    return TestClient(app), config, recorder


def test_health(tmp_path) -> None:
    client, _config, _recorder = _client(tmp_path)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "enabled": True}


def test_list_bindings(tmp_path) -> None:
    client, config, _recorder = _client(tmp_path)
    config.set_binding(control_key("dev", "button", 1, None), LightEffect(action="basculer"))

    resp = client.get("/bindings")

    assert resp.status_code == 200
    assert resp.json() == [{"key": "dev:button:1:", "action": "basculer", "couleur": None}]


def test_trigger_known_key_sends_effect(tmp_path) -> None:
    client, config, recorder = _client(tmp_path)
    key = control_key("dev", "button", 1, None)
    config.set_binding(key, LightEffect(action="allumer", couleur=[255, 180, 90], luminosite=70))

    resp = client.post(f"/trigger/{key}")

    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert recorder.calls == [
        ("http://192.168.1.50/api/webhook/test", {"action": "allumer", "couleur": [255, 180, 90], "luminosite": 70})
    ]


def test_trigger_unknown_key_returns_404(tmp_path) -> None:
    client, _config, recorder = _client(tmp_path)
    resp = client.post("/trigger/does-not-exist")
    assert resp.status_code == 404
    assert recorder.calls == []


def test_fire_ad_hoc_effect(tmp_path) -> None:
    client, _config, recorder = _client(tmp_path)

    resp = client.post("/fire", json={"action": "clignoter", "couleur": [0, 255, 0], "fois": 2, "vitesse": 150})

    assert resp.status_code == 200
    assert recorder.calls == [
        ("http://192.168.1.50/api/webhook/test", {"action": "clignoter", "couleur": [0, 255, 0], "fois": 2, "vitesse": 150})
    ]


def test_fire_unknown_action_returns_400(tmp_path) -> None:
    client, _config, recorder = _client(tmp_path)
    resp = client.post("/fire", json={"action": "n'importe quoi"})
    assert resp.status_code == 400
    assert recorder.calls == []
