"""core/usage.py : tokens de cache et coût Groq."""
import pytest

import core.usage as usage


@pytest.fixture
def usage_file(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "_FILE", tmp_path / "usage.json")
    return tmp_path / "usage.json"


def test_cache_tokens_are_priced(usage_file):
    # Haiku : 1 $/M entree, 5 $/M sortie ; lecture cache 0,1x, ecriture 1,25x
    usage.record(1_000_000, 0, source="chat", model="claude-haiku-4-5-20251001",
                 cache_read=1_000_000, cache_write=1_000_000)
    s = usage.get_stats()
    assert s["sources"]["chat"]["cost_usd"] == pytest.approx(1.0 + 0.1 + 1.25)
    assert s["sources"]["chat"]["cache_read_tokens"] == 1_000_000
    assert s["sources"]["chat"]["cache_write_tokens"] == 1_000_000
    assert s["sources"]["chat"]["calls"] == 1


def test_record_without_cache_unchanged(usage_file):
    usage.record(1000, 100, source="hud_vision", model="claude-haiku-4-5-20251001")
    assert usage.get_stats()["cost_usd"] == pytest.approx((1000 * 1 + 100 * 5) / 1e6)


def test_batch_discount_applies_to_cache(usage_file):
    usage.record(0, 0, source="learning", model="claude-sonnet-4-6", batch=True,
                 cache_read=1_000_000)
    assert usage.get_stats()["cost_usd"] == pytest.approx(3.0 * 0.1 * 0.5)


def test_groq_bills_minimum_10_seconds(usage_file):
    usage.record_groq(2.0)            # commande courte : facturee 10 s
    usage.record_groq(25.0)           # au-dela du minimum : duree reelle
    g = usage.get_stats()["groq"]
    assert g["calls"] == 2
    assert g["audio_seconds"] == pytest.approx(27.0)
    assert g["billed_seconds"] == pytest.approx(35.0)
    assert g["cost_usd"] == pytest.approx(35.0 / 3600 * 0.111, rel=1e-3)


def test_total_includes_groq_but_claude_cost_unchanged(usage_file):
    usage.record(1_000_000, 0, source="chat", model="claude-haiku-4-5-20251001")
    usage.record_groq(3600.0, model="whisper-large-v3-turbo")
    s = usage.get_stats()
    assert s["cost_usd"] == pytest.approx(1.0)          # Claude seul (compatibilite)
    assert s["total_usd"] == pytest.approx(1.0 + 0.04)


def test_reset_clears_groq(usage_file):
    usage.record_groq(5.0)
    usage.reset()
    assert usage.get_stats()["groq"]["calls"] == 0


def test_reset_sets_since_date(usage_file):
    usage.record(10, 10, source="chat")
    usage.reset()
    s = usage.get_stats()
    assert s["cost_usd"] == 0 and s["sources"] == {} and s["since"]


def test_legacy_file_without_new_fields_still_loads(usage_file):
    usage_file.write_text('{"input_tokens": 5, "output_tokens": 1, "sources": '
                          '{"chat": {"input_tokens": 5, "output_tokens": 1, "cost_usd": 0.5}}}')
    usage.record(0, 0, source="chat", cache_read=10)
    s = usage.get_stats()["sources"]["chat"]
    assert s["cache_read_tokens"] == 10 and s["calls"] == 1
