import json

from core import config

_FILE = config.data_path("usage.json")

# Tarifs $/1M tokens (input, output) par famille de modèle
_PRICES = {
    "claude-haiku-4-5":  (1.0, 5.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-opus-4-8":   (5.0, 25.0),
}
_DEFAULT_PRICE = (1.0, 5.0)   # haiku — tarif des tokens historiques non ventilés


def _price_for(model) -> tuple[float, float]:
    if model and not model.startswith("claude"):
        return (0.0, 0.0)   # autres services : tarif inconnu, rien n'est estimé
    for prefix, p in _PRICES.items():
        if model and model.startswith(prefix):
            return p
    return _DEFAULT_PRICE


def _load() -> dict:
    if _FILE.exists():
        try:
            return json.loads(_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"input_tokens": 0, "output_tokens": 0}


def _save(data: dict):
    _FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


# Groq (transcription Whisper) -- tarifs verifies le 2026-09-23 sur
# console.groq.com/docs/speech-to-text : $/heure d'audio, et toute requete de
# moins de 10 s est facturee 10 s.
_GROQ_PRICES_PER_HOUR = {
    "whisper-large-v3":       0.111,
    "whisper-large-v3-turbo": 0.04,
}
GROQ_MIN_BILLED_S = 10.0

# Prompt caching : l'API renvoie les tokens lus/ecrits en cache A PART de
# input_tokens (qui ne compte que la partie non cachee). Tarifs relatifs a
# l'input du modele : lecture 0,1x, ecriture (TTL 5 min) 1,25x.
_CACHE_READ_MULT  = 0.1
_CACHE_WRITE_MULT = 1.25


def record(input_tokens: int, output_tokens: int,
           source: str = "chat", model: str = None, batch: bool = False,
           cache_read: int = 0, cache_write: int = 0):
    """
    Comptabilise un appel API. `source` ventile le coût réel par consommateur
    (chat, hud_vision, multi_alert, learning, screen_parser). `batch=True`
    applique la remise Batch API (-50 %). Le coût est calculé au tarif du
    modèle réellement utilisé, tokens de cache (lecture/écriture) inclus —
    avant, ils n'étaient pas comptés du tout (coût chat sous-estimé).
    """
    data = _load()
    data["input_tokens"]  = data.get("input_tokens", 0) + input_tokens
    data["output_tokens"] = data.get("output_tokens", 0) + output_tokens

    pi, po = _price_for(model)
    cost = (input_tokens * pi + output_tokens * po
            + cache_read * pi * _CACHE_READ_MULT
            + cache_write * pi * _CACHE_WRITE_MULT) / 1_000_000
    if batch:
        cost *= 0.5
    src = data.setdefault("sources", {}).setdefault(
        source, {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0})
    src["input_tokens"]  += input_tokens
    src["output_tokens"] += output_tokens
    src["cache_read_tokens"]  = src.get("cache_read_tokens", 0) + cache_read
    src["cache_write_tokens"] = src.get("cache_write_tokens", 0) + cache_write
    src["calls"]          = src.get("calls", 0) + 1
    src["cost_usd"]       = round(src["cost_usd"] + cost, 6)
    data.setdefault("since", _today())

    _save(data)


def get_stats() -> dict:
    data = _load()
    inp = data.get("input_tokens", 0)
    out = data.get("output_tokens", 0)
    sources = data.get("sources", {})

    # Tokens accumulés avant la ventilation (historique) : tarif haiku
    legacy_in  = max(inp - sum(s.get("input_tokens", 0) for s in sources.values()), 0)
    legacy_out = max(out - sum(s.get("output_tokens", 0) for s in sources.values()), 0)
    pi, po = _DEFAULT_PRICE
    cost = (legacy_in * pi + legacy_out * po) / 1_000_000
    cost += sum(s.get("cost_usd", 0.0) for s in sources.values())

    groq = data.get("groq") or {"calls": 0, "audio_seconds": 0.0, "billed_seconds": 0.0,
                                "cost_usd": 0.0}
    # cost_usd = Claude seul (compatibilite) ; total_usd = Claude + Groq
    return {"input_tokens": inp, "output_tokens": out, "cost_usd": cost,
            "sources": sources, "since": data.get("since"),
            "groq": groq, "total_usd": cost + groq.get("cost_usd", 0.0)}


def record_groq(audio_seconds: float, model: str = "whisper-large-v3"):
    """Comptabilise une transcription Groq (duree reelle + duree facturee,
    minimum 10 s par requete)."""
    data = _load()
    billed = max(float(audio_seconds), GROQ_MIN_BILLED_S)
    cost = billed / 3600 * _GROQ_PRICES_PER_HOUR.get(model, _GROQ_PRICES_PER_HOUR["whisper-large-v3"])
    g = data.setdefault("groq", {"calls": 0, "audio_seconds": 0.0, "billed_seconds": 0.0,
                                  "cost_usd": 0.0})
    g["calls"] += 1
    g["audio_seconds"] = round(g["audio_seconds"] + float(audio_seconds), 2)
    g["billed_seconds"] = round(g["billed_seconds"] + billed, 2)
    g["cost_usd"] = round(g["cost_usd"] + cost, 6)
    g["model"] = model
    data.setdefault("since", _today())
    _save(data)


def groq_prices() -> dict:
    return dict(_GROQ_PRICES_PER_HOUR)


def _today() -> str:
    import datetime
    return datetime.date.today().isoformat()


def prices() -> dict:
    """Tarifs $/1M tokens (input, output) par famille de modèle, pour affichage."""
    return dict(_PRICES)


def reset():
    _save({"input_tokens": 0, "output_tokens": 0, "since": _today()})
