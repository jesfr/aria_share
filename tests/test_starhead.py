"""
Session AR -- client MCP StarHead (core/starhead.py) et son branchement dans
core/ai.py. Aucun appel reseau : le transport httpx est remplace par un faux
serveur (httpx.MockTransport) qui imite les reponses reelles observees le
2026-09-23 (SSE `event: message` / `data: {...}`, en-tete mcp-session-id,
erreur -32001 "Session not found").
"""
import asyncio
import json

import httpx
import pytest

import core.starhead as sh


def _sse(msg: dict) -> str:
    return f"event: message\ndata: {json.dumps(msg)}\n\n"


class FakeServer:
    """Serveur MCP minimal : sessions, tools/call, expiration de session a la demande."""

    def __init__(self, tool_text: str = '{"tts":"The Carrack...","ship":{"crew":6}}', fail=None):
        self.sessions = set()
        self.calls = []
        self.tool_text = tool_text
        self.fail = fail
        self.n_init = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            raise self.fail
        body = json.loads(request.content)
        sid = request.headers.get("mcp-session-id")
        method = body["method"]
        if method == "initialize":
            self.n_init += 1
            new = f"s{self.n_init}"
            self.sessions.add(new)
            return httpx.Response(200, headers={"content-type": "text/event-stream", "mcp-session-id": new},
                                  text=_sse({"jsonrpc": "2.0", "id": body["id"], "result": {"serverInfo": {}}}))
        if sid not in self.sessions:
            return httpx.Response(404, headers={"content-type": "application/json"},
                                  json={"jsonrpc": "2.0", "id": None,
                                        "error": {"code": -32001, "message": "Session not found"}})
        if method == "notifications/initialized":
            return httpx.Response(202)
        self.calls.append(body["params"])
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=_sse(
            {"jsonrpc": "2.0", "id": body["id"],
             "result": {"content": [{"type": "text", "text": self.tool_text}]}}))


@pytest.fixture
def server(monkeypatch):
    srv = FakeServer()
    real_client = httpx.AsyncClient

    def fake_client(*a, **kw):
        kw["transport"] = httpx.MockTransport(srv.handler)
        return real_client(*a, **kw)

    monkeypatch.setattr(sh.httpx, "AsyncClient", fake_client)
    monkeypatch.setattr(sh, "_session_id", None)
    return srv


def test_call_tool_returns_text_marked_for_translation(server):
    out = asyncio.run(sh.call_tool("sc_ship_info", {"ship": "Carrack"}))
    assert out.startswith("[Source : StarHead")
    assert '"tts":"The Carrack..."' in out
    assert server.calls == [{"name": "sc_ship_info", "arguments": {"ship": "Carrack"}}]


def test_session_reused_across_event_loops(server):
    # ARIA cree une event loop par question (asyncio.run dans WorkerThread)
    for _ in range(3):
        asyncio.run(sh.call_tool("sc_mining", {"material": "Quantanium"}))
    assert server.n_init == 1 and len(server.calls) == 3


def test_expired_session_is_reinitialized_once(server):
    asyncio.run(sh.call_tool("sc_mining", {"material": "Gold"}))
    server.sessions.clear()             # le serveur oublie la session
    out = asyncio.run(sh.call_tool("sc_mining", {"material": "Gold"}))
    assert out.startswith("[Source : StarHead")
    assert server.n_init == 2


def test_network_error_never_raises(server):
    server.fail = httpx.ConnectError("hors ligne")
    out = asyncio.run(sh.call_tool("sc_ship_info", {"ship": "Carrack"}))
    assert out.startswith("StarHead indisponible (ConnectError)")
    assert "search_vehicle" in out


def test_long_result_is_truncated(server):
    server.tool_text = json.dumps({"tts": "x", "blob": "y" * 10_000})
    out = asyncio.run(sh.call_tool("sc_ship_info", {"ship": "Carrack"}))
    assert len(out) < sh.MAX_RESULT_CHARS + 200 and out.endswith("…(tronqué)")


def test_frozen_definitions_cover_whole_catalog():
    tools = sh.load_tools(sh.ALL_TOOLS)
    assert [t["name"] for t in tools] == list(sh.ALL_TOOLS)   # ordre du catalogue
    assert len(sh.ALL_TOOLS) == 17
    for t in tools:
        assert t["input_schema"]["type"] == "object"
        assert t["description"].startswith("[StarHead")


def test_defaults_are_the_14_recommended_tools():
    assert len(sh.DEFAULT_TOOLS) == 14
    assert set(sh.ALL_TOOLS) - set(sh.DEFAULT_TOOLS) == {
        "sc_component_info", "sc_shop_inventory", "sc_search"}
    for name in ("sc_fps_item_info", "sc_loadout_calc", "sc_find_components", "sc_find_commodities"):
        assert name in sh.DEFAULT_TOOLS


def test_enabled_names_follow_user_choice():
    assert sh.enabled_names({}) == sh.DEFAULT_TOOLS                  # jamais choisi
    assert sh.enabled_names({"starhead_tools": []}) == ()             # tout decoche
    assert sh.enabled_names({"starhead_tools": ["sc_search", "sc_mining", "inconnu"]}) == (
        "sc_mining", "sc_search")                                     # ordre catalogue, inconnus ignores


def test_catalog_entries_are_complete():
    for t in sh.CATALOG:
        assert t["title"] and t["desc"] and t["group"]
        if not t["default"]:
            assert t.get("note"), f"{t['name']} : expliquer pourquoi il n'est pas recommande"


# ── Branchement dans core/ai.py ──────────────────────────────────────────────
import core.ai as ai
import core.config as config


def test_tools_included_only_when_enabled(monkeypatch):
    monkeypatch.setattr(config, "load", lambda: {"ai_provider": "anthropic", "starhead_enabled": True})
    names = [t["name"] for t in ai._tools_with_cache()]
    assert "sc_trade_route" in names and "search_vehicle" in names
    assert "cache_control" in ai._tools_with_cache()[-1]

    assert len([n for n in names if n.startswith("sc_")]) == 14      # defaut

    monkeypatch.setattr(config, "load", lambda: {"ai_provider": "anthropic", "starhead_enabled": True,
                                                 "starhead_tools": ["sc_search", "sc_mining"]})
    names = [t["name"] for t in ai._tools_with_cache()]
    assert [n for n in names if n.startswith("sc_")] == ["sc_mining", "sc_search"]

    monkeypatch.setattr(config, "load", lambda: {"ai_provider": "anthropic", "starhead_enabled": False})
    names = [t["name"] for t in ai._tools_with_cache()]
    assert not any(n.startswith("sc_") for n in names)


def test_execute_tool_routes_to_starhead(monkeypatch):
    seen = []

    async def fake_call(name, args):
        seen.append((name, args))
        return "ok"

    monkeypatch.setattr(config, "load", lambda: {"ai_provider": "anthropic", "starhead_enabled": True})
    monkeypatch.setattr(ai.starhead, "call_tool", fake_call)
    assert asyncio.run(ai._execute_tool("sc_where_to_buy", {"item": "P4-AR"})) == "ok"
    assert seen == [("sc_where_to_buy", {"item": "P4-AR"})]

    monkeypatch.setattr(config, "load", lambda: {"ai_provider": "anthropic", "starhead_enabled": False})
    assert "désactivé" in asyncio.run(ai._execute_tool("sc_where_to_buy", {"item": "P4-AR"}))

    # outil decoche individuellement : refuse meme si StarHead est actif
    monkeypatch.setattr(config, "load", lambda: {"ai_provider": "anthropic", "starhead_enabled": True, "starhead_tools": ["sc_mining"]})
    assert "désactivé" in asyncio.run(ai._execute_tool("sc_where_to_buy", {"item": "P4-AR"}))
    assert len(seen) == 1
