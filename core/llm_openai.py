"""Services « compatibles OpenAI » présentés comme le client Anthropic.

Le reste d'ARIA parle le format Anthropic (core/ai.py, core/screen_parser.py) :
on traduit ici la demande à l'aller et la réponse au retour, pour que changer de
service ne change rien ailleurs.
"""
from __future__ import annotations

import json
import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass, field

import httpx

_log = logging.getLogger("llm")

# Les modèles qui réfléchissent comptent leur réflexion dans la limite de sortie
MIN_OUTPUT_TOKENS = 1200
TIMEOUT = httpx.Timeout(60.0, connect=10.0)

# Certains modèles traduisent les arguments des outils en anglais, ce qui casse
# la recherche des commandes en français
FRENCH_ARGS = ("Dans les arguments des outils, garde les noms d'actions et les mots-clés en français, "
               "tels que le pilote les dit.")


class LLMError(Exception):
    def __init__(self, user_message: str, status: int = 0, detail: str = ""):
        super().__init__(f"{status} {detail}".strip() or user_message)
        self.user_message = user_message
        self.status = status


@dataclass
class TextBlock:
    text: str
    type: str = "text"


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict
    type: str = "tool_use"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass
class Message:
    content: list = field(default_factory=list)
    stop_reason: str = "end_turn"
    usage: Usage = field(default_factory=Usage)


# ── Traduction de la demande ──────────────────────────────────────────────────
def _get(block, name, default=None):
    return block.get(name, default) if isinstance(block, dict) else getattr(block, name, default)


def _system_text(system) -> str:
    if not system:
        return ""
    if isinstance(system, str):
        return system
    return "\n\n".join(_get(b, "text", "") for b in system)


def to_openai_messages(messages: list, system=None) -> list[dict]:
    out = []
    text = _system_text(system)
    if text:
        out.append({"role": "system", "content": text})
    for msg in messages:
        role, content = msg["role"], msg["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        texts, calls, parts, results = [], [], [], []
        for block in content:
            kind = _get(block, "type")
            if kind == "text":
                texts.append(_get(block, "text", ""))
                parts.append({"type": "text", "text": _get(block, "text", "")})
            elif kind == "tool_use":
                calls.append({"id": _get(block, "id"), "type": "function", "function": {
                    "name": _get(block, "name"),
                    "arguments": json.dumps(_get(block, "input") or {}, ensure_ascii=False)}})
            elif kind == "tool_result":
                results.append({"role": "tool", "tool_call_id": _get(block, "tool_use_id"),
                                "content": str(_get(block, "content", ""))})
            elif kind == "image":
                src = _get(block, "source")
                parts.append({"type": "image_url", "image_url": {
                    "url": f"data:{src['media_type']};base64,{src['data']}"}})
        if results:
            out.extend(results)
        elif role == "assistant":
            item = {"role": "assistant", "content": " ".join(texts) or None}
            if calls:
                item["tool_calls"] = calls
            out.append(item)
        else:
            out.append({"role": role, "content": parts or " ".join(texts)})
    return out


def to_openai_tools(tools: list) -> list[dict]:
    return [{"type": "function", "function": {
        "name": t["name"], "description": t.get("description", ""),
        "parameters": t.get("input_schema") or {"type": "object", "properties": {}}}} for t in tools]


# ── Traduction de la réponse ──────────────────────────────────────────────────
_THINK = re.compile(r"<think>.*?(</think>|$)", re.S)


def _message(text: str, calls: list[dict], finish: str | None, usage: dict | None) -> Message:
    content = []
    text = _THINK.sub("", text or "").strip()
    if text:
        content.append(TextBlock(text))
    for i, call in enumerate(calls):
        try:
            args = json.loads(call.get("arguments") or "{}")
        except ValueError:
            args = {}
        content.append(ToolUseBlock(call.get("id") or f"call_{i}", call.get("name", ""),
                                    args if isinstance(args, dict) else {}))
    stop = "tool_use" if calls else "max_tokens" if finish == "length" else "end_turn"
    usage = usage or {}
    return Message(content, stop, Usage(usage.get("prompt_tokens", 0) or 0,
                                        usage.get("completion_tokens", 0) or 0))


def _error(status: int, body: str) -> LLMError:
    if status == 429:
        msg = "Limite du service d'IA atteinte. Réessaie dans un moment, ou change d'IA dans les Paramètres."
    elif status in (401, 403):
        msg = "Clé refusée par le service d'IA. Vérifie-la dans les Paramètres, page IA et clés."
    elif status == 404:
        msg = "Modèle ou adresse introuvable. Vérifie la page IA et clés des Paramètres."
    elif status == 413:
        msg = "Demande trop longue pour ce service d'IA."
    else:
        msg = "Le service d'IA a renvoyé une erreur."
    return LLMError(msg, status, body[:300])


class _Stream:
    """Imite client.messages.stream() : text_stream puis get_final_message()."""

    def __init__(self, response: httpx.Response):
        self._response = response
        self._text, self._calls = [], {}
        self._finish = None
        self._usage = None

    @property
    def text_stream(self):
        for line in self._response.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            self._usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage") or self._usage
            for choice in chunk.get("choices") or []:
                self._finish = choice.get("finish_reason") or self._finish
                delta = choice.get("delta") or {}
                for call in delta.get("tool_calls") or []:
                    slot = self._calls.setdefault(call.get("index", 0), {"id": "", "name": "", "arguments": ""})
                    fn = call.get("function") or {}
                    slot["id"] = call.get("id") or slot["id"]
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
                piece = delta.get("content")
                if piece:
                    self._text.append(piece)
                    yield piece

    def get_final_message(self) -> Message:
        calls = [self._calls[i] for i in sorted(self._calls)]
        return _message("".join(self._text), calls, self._finish, self._usage)


class OpenAIClient:
    """client.messages.create(...) et client.messages.stream(...)."""

    def __init__(self, base_url: str, key: str = "", fallback: str = "",
                 max_tokens_field: str = "max_tokens", transport: httpx.BaseTransport | None = None):
        if not base_url:
            raise LLMError("Aucune adresse pour ce service d'IA. Complète la page IA et clés.")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._http = httpx.Client(base_url=base_url, headers=headers, timeout=TIMEOUT, transport=transport)
        self._fallback = fallback
        self._field = max_tokens_field
        self.messages = self

    def _body(self, model, messages, max_tokens, system, tools, stream, extra: bool) -> dict:
        if tools:
            system = _system_text(system) + "\n\n" + FRENCH_ARGS
        body = {"model": model, "messages": to_openai_messages(messages, system),
                self._field: max(max_tokens, MIN_OUTPUT_TOKENS)}
        if tools:
            body["tools"] = to_openai_tools(tools)
        if stream:
            body["stream"] = True
        if extra:   # réglages facultatifs, retirés si le service les refuse
            if stream:
                body["stream_options"] = {"include_usage": True}
            if "gpt-oss" in model:
                body["reasoning_effort"] = "low"
        return body

    def _open(self, model, messages, max_tokens, system, tools, stream) -> httpx.Response:
        """Envoie la demande ; réessaie sans les options, puis avec le modèle de secours."""
        models = [model] + ([self._fallback] if self._fallback and self._fallback != model else [])
        error = None
        for name in models:
            for extra in (True, False):
                body = self._body(name, messages, max_tokens, system, tools, stream, extra)
                try:
                    request = self._http.build_request("POST", "/chat/completions", json=body)
                    response = self._http.send(request, stream=True)
                except httpx.HTTPError as e:
                    raise LLMError("Le service d'IA ne répond pas. Vérifie ta connexion.",
                                   detail=type(e).__name__) from e
                if response.status_code == 200:
                    return response
                detail = response.read().decode("utf-8", "replace")
                response.close()
                error = _error(response.status_code, detail)
                if response.status_code != 400:
                    break
            if error.status != 429:
                break
            _log.warning(f"Limite atteinte sur {name}")
        raise error

    def create(self, *, model, messages, max_tokens, system=None, tools=None, output_config=None) -> Message:
        if output_config:   # réponse JSON imposée : décrite en clair
            schema = json.dumps(output_config["format"]["schema"], ensure_ascii=False)
            system = (_system_text(system) + "\n\nRéponds uniquement par un objet JSON, sans texte autour, "
                      f"conforme à ce schéma : {schema}").strip()
        response = self._open(model, messages, max_tokens, system, tools, stream=False)
        try:
            data = json.loads(response.read())
            choice = data["choices"][0]
            msg = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise LLMError("Réponse illisible du service d'IA.", detail=type(e).__name__) from e
        finally:
            response.close()
        calls = [{"id": c.get("id"), "name": c["function"]["name"], "arguments": c["function"].get("arguments")}
                 for c in msg.get("tool_calls") or []]
        result = _message(msg.get("content") or "", calls, choice.get("finish_reason"), data.get("usage"))
        if output_config and result.content and result.content[0].type == "text":
            found = re.search(r"\{.*\}", result.content[0].text, re.S)
            if found:
                result.content[0].text = found.group(0)
        return result

    @contextmanager
    def stream(self, *, model, messages, max_tokens, system=None, tools=None):
        response = self._open(model, messages, max_tokens, system, tools, stream=True)
        try:
            yield _Stream(response)
        finally:
            response.close()
