"""Saisie des clés API. Le vrai .env n'est jamais touché."""
import os

import pytest

from core import api_keys, llm

FAKE = "sk-ant-test_0000000000"


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    monkeypatch.setattr(api_keys, "env_file", lambda: path)
    for key in api_keys.KEYS:
        monkeypatch.setenv(key, "x")   # restauré après le test
        monkeypatch.delenv(key)
    return path


def test_saves_keys_and_keeps_other_lines(env):
    env.write_text("# mes réglages\nAUTRE=1\nGROQ_API_KEY=ancienne_cle_000\n", encoding="utf-8")
    llm._client = object()
    assert api_keys.save({"ANTHROPIC_API_KEY": f"  {FAKE} ", "GROQ_API_KEY": ""}) == ["ANTHROPIC_API_KEY"]
    text = env.read_text(encoding="utf-8")
    assert text == f"# mes réglages\nAUTRE=1\nGROQ_API_KEY=ancienne_cle_000\nANTHROPIC_API_KEY={FAKE}\n"
    assert os.environ["ANTHROPIC_API_KEY"] == FAKE
    assert llm._client is None


def test_replaces_an_existing_key_once(env):
    env.write_text("GROQ_API_KEY=ancienne_cle_000\n", encoding="utf-8")
    api_keys.save({"GROQ_API_KEY": "gsk_nouvelle_cle_111"})
    assert env.read_text(encoding="utf-8") == "GROQ_API_KEY=gsk_nouvelle_cle_111\n"
    assert api_keys.missing() == ["ANTHROPIC_API_KEY"]


@pytest.mark.parametrize("bad", ["abc", "cle avec espaces 000", "cle\nAUTRE=injectee_000", '"sk-ant-0000000000"'])
def test_rejects_what_is_not_a_key_and_writes_nothing(env, bad):
    with pytest.raises(ValueError):
        api_keys.save({"ANTHROPIC_API_KEY": bad, "GROQ_API_KEY": "gsk_nouvelle_cle_111"})
    assert not env.exists()
    assert api_keys.missing() == list(api_keys.KEYS)
