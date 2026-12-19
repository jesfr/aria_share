"""
Point d'entrée unique API Anthropic : client partagé, registre des modèles,
usage systématiquement comptabilisé par source.

Sources : chat | screen_parser (hud_vision, multi_alert, learning : v1)
"""
import logging
import time

import anthropic
from dotenv import load_dotenv

from core import usage

load_dotenv()

_log = logging.getLogger("llm")

# ── Registre des modèles (un seul endroit à changer) ─────────────────────────
MODEL_CHAT            = "claude-haiku-4-5-20251001"   # chat + tools + streaming
MODEL_VISION          = "claude-haiku-4-5-20251001"   # zones HUD + screen_parser
MODEL_VISION_FALLBACK = "claude-sonnet-4-6"           # screen_parser si 0 items
MODEL_ANALYZE         = "claude-sonnet-4-6"           # analyze_zone (batch)
MODEL_DEEP            = "claude-opus-4-8"             # analyze_zone_deep (batch)

_client = None


def client() -> anthropic.Anthropic:
    """Client partagé unique (créé au premier usage)."""
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _record(source: str, model, resp, batch: bool = False):
    try:
        u = resp.usage
        usage.record(u.input_tokens, u.output_tokens,
                     source=source, model=model, batch=batch,
                     cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
                     cache_write=getattr(u, "cache_creation_input_tokens", 0) or 0)
    except Exception as e:
        _log.debug(f"usage record ({source}): {e}")


def messages(source: str, **kwargs):
    """
    client.messages.create(**kwargs) + usage comptabilisé sous `source`.
    Mêmes paramètres et même valeur de retour que messages.create.
    """
    resp = client().messages.create(**kwargs)
    _record(source, kwargs.get("model"), resp)
    return resp


def record_stream_usage(source: str, model, final_message):
    """Comptabilise l'usage d'un stream (à appeler avec get_final_message())."""
    _record(source, model, final_message)


def batch_single(source: str, *, model: str, max_tokens: int, messages: list,
                 system=None, poll_s: float = 5.0, timeout_s: float = 1800.0,
                 progress_cb=None):
    """
    Envoie UNE requête via la Batch API (-50 % sur le prix) et attend le
    résultat. Bloquant — à appeler dans un thread (usage : analyses
    d'apprentissage, hors temps réel). Retourne le Message comme
    messages.create ; lève TimeoutError/RuntimeError en échec.
    """
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    params = {"model": model, "max_tokens": max_tokens, "messages": messages}
    if system is not None:
        params["system"] = system

    batch = client().messages.batches.create(requests=[
        Request(custom_id="single", params=MessageCreateParamsNonStreaming(**params))
    ])
    _log.info(f"Batch {batch.id} cree ({source}, {model})")

    t0 = time.time()
    while True:
        b = client().messages.batches.retrieve(batch.id)
        if b.processing_status == "ended":
            break
        if time.time() - t0 > timeout_s:
            try:
                client().messages.batches.cancel(batch.id)
            except Exception:
                pass
            raise TimeoutError(f"Batch {batch.id} non terminé après {timeout_s:.0f}s")
        if progress_cb:
            progress_cb(f"Analyse en file Batch… {int(time.time() - t0)}s")
        time.sleep(poll_s)

    for result in client().messages.batches.results(batch.id):
        if result.result.type == "succeeded":
            msg = result.result.message
            _record(source, model, msg, batch=True)
            _log.info(f"Batch {batch.id} termine en {time.time() - t0:.0f}s "
                      f"({msg.usage.input_tokens} in / {msg.usage.output_tokens} out, -50%)")
            return msg
        raise RuntimeError(f"Batch {batch.id}: résultat {result.result.type}")

    raise RuntimeError(f"Batch {batch.id}: aucun résultat retourné")


def batch_many(source: str, *, model: str, max_tokens: int, requests: list,
               system=None, poll_s: float = 5.0, timeout_s: float = 3600.0,
               progress_cb=None) -> dict:
    """
    Comme batch_single mais pour PLUSIEURS requetes dans un seul job Batch
    API (-50%) -- usage : labelliser un lot d'images en une
    fois plutot qu'un batch_single par frame (chacun avec sa propre attente
    de plusieurs minutes). Bloquant, a appeler dans un thread/script hors
    temps reel.

    `requests` : liste de {"custom_id": str, "messages": list, "max_tokens":
    optionnel, "system": optionnel} -- custom_id doit etre unique par requete.
    Retourne {custom_id: Message} pour les requetes reussies uniquement ; un
    echec individuel (contenu refuse, erreur cote API) est logue et absent du
    dict plutot que de faire echouer tout le lot.
    """
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    batch_requests = []
    for req in requests:
        params = {"model": model, "max_tokens": req.get("max_tokens", max_tokens),
                  "messages": req["messages"]}
        req_system = req.get("system", system)
        if req_system is not None:
            params["system"] = req_system
        batch_requests.append(Request(custom_id=req["custom_id"],
                                      params=MessageCreateParamsNonStreaming(**params)))

    batch = client().messages.batches.create(requests=batch_requests)
    _log.info(f"Batch {batch.id} cree ({source}, {model}, {len(batch_requests)} requetes)")

    t0 = time.time()
    while True:
        b = client().messages.batches.retrieve(batch.id)
        if b.processing_status == "ended":
            break
        if time.time() - t0 > timeout_s:
            try:
                client().messages.batches.cancel(batch.id)
            except Exception:
                pass
            raise TimeoutError(f"Batch {batch.id} non termine apres {timeout_s:.0f}s")
        if progress_cb:
            progress_cb(f"Batch en cours... {int(time.time() - t0)}s "
                       f"({b.request_counts.succeeded}/{len(batch_requests)})")
        time.sleep(poll_s)

    results = {}
    for result in client().messages.batches.results(batch.id):
        if result.result.type == "succeeded":
            msg = result.result.message
            _record(source, model, msg, batch=True)
            results[result.custom_id] = msg
        else:
            _log.warning(f"Batch {batch.id} requete {result.custom_id}: {result.result.type}")
    _log.info(f"Batch {batch.id} termine en {time.time() - t0:.0f}s : "
             f"{len(results)}/{len(batch_requests)} reussies")
    return results
