"""Choix du service d'IA : traduction vers le format OpenAI, limites, clés.
Aucun appel réseau : les réponses viennent d'un faux transport."""
import json

import httpx
import pytest

import core.ai as ai
from core import api_keys, config, llm, providers, settings_model
from core.llm_openai import LLMError, OpenAIClient, to_openai_messages, ToolUseBlock, TextBlock

TOOLS = [{"name": "get_keybind", "description": "d", "cache_control": {"type": "ephemeral"},
          "input_schema": {"type": "object", "properties": {"action": {"type": "string"}}}}]


def _sse(*chunks):
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"


def _client(handler, **kwargs):
    return OpenAIClient("https://exemple.test/v1", "cle", transport=httpx.MockTransport(handler), **kwargs)


def test_history_with_tools_is_translated():
    messages = [
        {"role": "user", "content": "la touche ?"},
        {"role": "assistant", "content": [TextBlock("Je regarde."), ToolUseBlock("a1", "get_keybind", {"action": "train"})]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a1", "content": "touche N"}]},
    ]
    out = to_openai_messages(messages, system=[{"type": "text", "text": "Tu es ARIA"}])
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool"]
    assert out[2]["tool_calls"][0]["function"] == {"name": "get_keybind", "arguments": '{"action": "train"}'}
    assert out[3] == {"role": "tool", "tool_call_id": "a1", "content": "touche N"}


def test_image_is_sent_as_data_url():
    out = to_openai_messages([{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
        {"type": "text", "text": "lis"}]}])
    assert out[0]["content"][0]["image_url"]["url"] == "data:image/png;base64,AAAA"


def test_stream_returns_text_then_tool_call():
    def handler(request):
        body = json.loads(request.content)
        assert body["stream"] and body["tools"][0]["function"]["name"] == "get_keybind"
        assert "cache_control" not in request.content.decode()
        return httpx.Response(200, text=_sse(
            {"choices": [{"delta": {"content": "Je "}}]},
            {"choices": [{"delta": {"content": "regarde."}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "t1",
                                                    "function": {"name": "get_keybind", "arguments": '{"act'}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": 'ion": "train"}'}}]},
                          "finish_reason": "tool_calls"}]},
            {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 3}}))

    with _client(handler).messages.stream(model="m", max_tokens=300, messages=[{"role": "user", "content": "x"}],
                                          tools=TOOLS) as stream:
        assert "".join(stream.text_stream) == "Je regarde."
        final = stream.get_final_message()
    assert final.stop_reason == "tool_use"
    assert final.content[1].input == {"action": "train"}
    assert not hasattr(final.content[1], "text")   # core/ai.py trie les blocs ainsi
    assert final.usage.input_tokens == 10


def test_limit_reached_uses_fallback_model_then_explains():
    seen = []

    def handler(request):
        model = json.loads(request.content)["model"]
        seen.append(model)
        if model == "secours":
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})
        return httpx.Response(429, json={})

    reply = _client(handler, fallback="secours").messages.create(
        model="principal", max_tokens=10, messages=[{"role": "user", "content": "x"}])
    assert reply.content[0].text == "ok" and seen == ["principal", "secours"]

    with pytest.raises(LLMError) as error:
        _client(lambda r: httpx.Response(429, json={})).messages.create(
            model="principal", max_tokens=10, messages=[{"role": "user", "content": "x"}])
    assert error.value.status == 429 and "Limite" in error.value.user_message


def test_refused_options_are_dropped():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        if "reasoning_effort" in bodies[-1]:
            return httpx.Response(400, json={"error": "unknown parameter"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

    _client(handler).messages.create(model="openai/gpt-oss-120b", max_tokens=10,
                                     messages=[{"role": "user", "content": "x"}])
    assert len(bodies) == 2 and "reasoning_effort" not in bodies[1]


def test_structured_output_keeps_only_the_json():
    def handler(request):
        assert "schéma" in json.loads(request.content)["messages"][0]["content"]
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": "<think>…</think>```json\n{\"a\": 1}\n```"}}]})

    reply = _client(handler).messages.create(model="m", max_tokens=10, messages=[{"role": "user", "content": "x"}],
                                             output_config={"format": {"schema": {"type": "object"}}})
    assert json.loads(reply.content[0].text) == {"a": 1}


def test_default_provider_is_free_key_and_says_when_it_is_missing(monkeypatch):
    monkeypatch.setattr(config, "load", lambda: {})
    monkeypatch.setattr(llm, "_client", None)
    assert providers.current_id() == "groq"
    assert api_keys.missing() == ["GROQ_API_KEY"]
    with pytest.raises(LLMError) as error:
        llm.client()
    assert "clé" in error.value.user_message


def test_client_follows_the_settings(monkeypatch):
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_fausse_cle_000")
    monkeypatch.setattr(config, "load", lambda: {})
    first = llm.client()
    assert isinstance(first, OpenAIClient) and llm.client() is first
    monkeypatch.setattr(config, "load", lambda: {"ai_provider": "custom", "ai_model": "m",
                                                 "ai_base_url": "http://localhost:1234/v1/"})
    assert llm.client() is not first and llm.chat_model() == "m"
    assert api_keys.missing() == []


def test_free_offers_do_not_send_starhead(monkeypatch):
    monkeypatch.setattr(config, "load", lambda: {"starhead_enabled": True, "ai_provider": "groq"})
    assert not any(t["name"].startswith("sc_") for t in ai._tools_with_cache())
    assert "Outils sc_*" not in ai.build_system_prompt()
    monkeypatch.setattr(config, "load", lambda: {"starhead_enabled": True, "ai_provider": "anthropic"})
    assert any(t["name"].startswith("sc_") for t in ai._tools_with_cache())


def test_custom_address_cannot_be_changed_from_the_widget():
    clean, errors = settings_model.sanitize({"ai_base_url": "https://ailleurs.test", "ai_provider": "groq"})
    assert clean == {"ai_provider": "groq"} and errors


def test_custom_provider_needs_a_safe_address_and_a_model():
    values = {"hotkey": "f17", "ai_provider": "custom", "ai_base_url": "http://ailleurs.test/v1", "ai_model": ""}
    assert len(settings_model.problems(values)) == 2
    values.update(ai_base_url="https://ailleurs.test/v1", ai_model="m")
    assert settings_model.problems(values) == []


def test_game_folder_found_without_touching_a_chosen_path(tmp_path):
    from core import game_folder
    live = tmp_path / "Jeux" / "StarCitizen" / "LIVE"
    live.mkdir(parents=True)
    (live / "Game.log").write_text("", encoding="utf-8")
    defaults = {"gamelog_path": str(tmp_path / "absent" / "Game.log"),
                "screenshot_folder": str(tmp_path / "absent" / "screenshots")}
    cfg = dict(defaults, screenshot_folder="D:/choisi/par/le/joueur")
    assert game_folder.fill_game_paths(cfg, defaults, [tmp_path])
    assert cfg["gamelog_path"] == str(live / "Game.log")
    assert cfg["screenshot_folder"] == "D:/choisi/par/le/joueur"


@pytest.mark.parametrize("provider", ["groq", "anthropic", "custom"])
def test_widget_can_save_back_everything_it_received(provider):
    cfg = dict(config.load_defaults(), ai_provider=provider, ai_model="m", ai_base_url="https://exemple.test/v1")
    values = settings_model.current_values(cfg)
    assert "ai_base_url" not in values
    clean, errors = settings_model.sanitize(values)
    assert errors == []
    assert settings_model.problems({**values, **clean}) == []
    assert settings_model.merge_into_config(cfg, clean)["ai_base_url"] == "https://exemple.test/v1"
