"""
Session AP — pont HTTP local pour le widget iCUE Xeneon Edge.

Demarre un vrai serveur sur un port ephemere (port=0, choisi par l'OS) et
fait de vraies requetes HTTP dessus -- pas de mock du protocole HTTP lui-meme,
seuls les providers (state/action) sont des doubles de test.
"""
import json
import urllib.request
import urllib.error

import pytest

import core.xeneon_bridge as bridge

TOKEN = "jeton-de-test"


@pytest.fixture
def running_bridge():
    calls = {"actions": []}

    def state_provider():
        return {"aria": {"muted": False}, "flight_mode": "scm"}

    def action_handler(action):
        calls["actions"].append(action)
        if action == "toggle_mute":
            return {"ok": True, "muted": True}
        return {"ok": False, "error": f"action inconnue: {action}"}

    def api_handler(method, path, query, body):
        calls.setdefault("api", []).append((method, path, body))
        return 200, {"ok": True, "echo": body}

    port = bridge.start(state_provider, action_handler, port=0,
                        token=TOKEN, api_handler=api_handler)
    yield port, calls
    bridge.stop()


def _get(port, path, token=TOKEN):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
    if token is not None:
        req.add_header(bridge.TOKEN_HEADER, token)
    with urllib.request.urlopen(req, timeout=2) as resp:
        return resp.status, json.loads(resp.read()), dict(resp.headers)


def _post(port, path, body=b"", token=TOKEN):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, method="POST")
    if token is not None:
        req.add_header(bridge.TOKEN_HEADER, token)
    with urllib.request.urlopen(req, timeout=2) as resp:
        return resp.status, json.loads(resp.read())


def test_status_returns_state_provider_payload(running_bridge):
    port, _ = running_bridge
    status, data, _ = _get(port, "/status")
    assert status == 200
    assert data == {"aria": {"muted": False}, "flight_mode": "scm"}


def test_status_sets_cors_header(running_bridge):
    port, _ = running_bridge
    _, _, headers = _get(port, "/status")
    assert headers.get("Access-Control-Allow-Origin") == "*"


def test_unknown_get_path_is_404(running_bridge):
    port, _ = running_bridge
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(port, "/nope")
    assert exc.value.code == 404


def test_post_action_dispatches_to_handler(running_bridge):
    port, calls = running_bridge
    status, data = _post(port, "/action/toggle_mute")
    assert status == 200
    assert data == {"ok": True, "muted": True}
    assert calls["actions"] == ["toggle_mute"]


def test_post_unknown_action_returns_ok_false(running_bridge):
    port, _ = running_bridge
    status, data = _post(port, "/action/self_destruct")
    assert status == 200
    assert data["ok"] is False


def test_is_running_reflects_lifecycle():
    assert bridge.is_running() is False
    port = bridge.start(lambda: {}, lambda a: {}, port=0, token=TOKEN)
    assert bridge.is_running() is True
    assert bridge.current_port() == port
    bridge.stop()


# ── Jeton (session AS) ────────────────────────────────────────────────────────
@pytest.mark.parametrize("token", [None, "", "mauvais"])
def test_requests_without_valid_token_are_rejected(running_bridge, token):
    port, calls = running_bridge
    for call in (lambda: _get(port, "/status", token=token),
                 lambda: _post(port, "/action/toggle_mute", token=token),
                 lambda: _post(port, "/settings", body=b'{"values": {}}', token=token)):
        with pytest.raises(urllib.error.HTTPError) as exc:
            call()
        assert exc.value.code == 401
    assert calls["actions"] == [] and "api" not in calls


def test_bridge_without_token_refuses_everything():
    port = bridge.start(lambda: {"secret": 1}, lambda a: {}, port=0, token="")
    try:
        with pytest.raises(urllib.error.HTTPError) as exc:
            _get(port, "/status", token="")
        assert exc.value.code == 401
    finally:
        bridge.stop()


def test_preflight_allows_token_header(running_bridge):
    port, _ = running_bridge
    req = urllib.request.Request(f"http://127.0.0.1:{port}/settings", method="OPTIONS")
    with urllib.request.urlopen(req, timeout=2) as resp:
        assert resp.status == 204
        assert bridge.TOKEN_HEADER in resp.headers.get("Access-Control-Allow-Headers", "")


def test_settings_routes_go_to_api_handler_with_json_body(running_bridge):
    port, calls = running_bridge
    status, data = _post(port, "/settings", body=json.dumps({"values": {"font_size": 10}}).encode())
    assert status == 200 and data["echo"] == {"values": {"font_size": 10}}
    status, data, _ = _get(port, "/settings/cost")
    assert calls["api"] == [("POST", "/settings", {"values": {"font_size": 10}}),
                            ("GET", "/settings/cost", None)]


def test_invalid_json_body_is_400(running_bridge):
    port, _ = running_bridge
    with pytest.raises(urllib.error.HTTPError) as exc:
        _post(port, "/settings", body=b"{pas du json")
    assert exc.value.code == 400


def test_new_token_is_random_and_long():
    a, b = bridge.new_token(), bridge.new_token()
    assert a != b and len(a) >= 20


def test_post_action_with_subpath_is_passed_to_handler(running_bridge):
    port, calls = running_bridge
    status, data = _post(port, "/action/trigger/v_deploy_landing_system")
    assert "trigger/v_deploy_landing_system" in calls["actions"]

