"""Services d'IA proposés dans Paramètres > IA et clés.

Un seul endroit décrit chaque service : adresse, nom de sa clé dans .env,
modèles par défaut et limites. « light » = offre gratuite aux quotas serrés :
les outils StarHead (très longs) ne sont pas envoyés et l'historique est court.
"""
from __future__ import annotations

from dataclasses import dataclass

from core import config

DEFAULT = "groq"


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    help: str
    base_url: str = ""
    key_env: str = ""          # vide = aucune clé
    key_url: str = ""          # page où créer la clé
    chat: str = ""
    fallback: str = ""         # essayé si la limite du modèle principal est atteinte
    vision: str = ""           # lecture des prix sur capture ; vide = non proposée
    light: bool = False
    max_tokens_field: str = "max_tokens"


PROVIDERS = {p.id: p for p in (
    Provider(
        "groq", "Groq — clé gratuite (conseillé)",
        "Gratuit, sans carte bancaire : environ 100 questions par jour. La même clé sert à comprendre "
        "ta voix. Traitement aux États-Unis. Outils StarHead coupés.",
        base_url="https://api.groq.com/openai/v1", key_env="GROQ_API_KEY",
        key_url="https://console.groq.com/keys",
        chat="openai/gpt-oss-120b", fallback="qwen/qwen3.8-27b", vision="qwen/qwen3.8-27b",
        light=True, max_tokens_field="max_completion_tokens"),
    Provider(
        "anthropic", "Claude (Anthropic) — payant",
        "La meilleure qualité, avec tous les outils StarHead et la lecture des prix à l'écran. "
        "Facturé à l'usage par Anthropic.",
        key_env="ANTHROPIC_API_KEY", key_url="https://console.anthropic.com/settings/keys",
        chat="claude-haiku-4-5-20251001", vision="claude-haiku-4-5-20251001"),
    Provider(
        "openai", "OpenAI (ChatGPT) — payant",
        "Facturé à l'usage par OpenAI. Un abonnement ChatGPT ne donne pas de clé.",
        base_url="https://api.openai.com/v1", key_env="OPENAI_API_KEY",
        key_url="https://platform.openai.com/api-keys",
        chat="gpt-6-luna", vision="gpt-6-luna", max_tokens_field="max_completion_tokens"),
    Provider(
        "mistral", "Mistral — payant",
        "Service français, facturé à l'usage.",
        base_url="https://api.mistral.ai/v1", key_env="MISTRAL_API_KEY",
        key_url="https://console.mistral.ai/api-keys",
        chat="mistral-small-latest", vision="mistral-small-latest"),
    Provider(
        "gemini", "Gemini (Google) — payant en Europe",
        "Les conditions de Google imposent une clé avec facturation activée en Europe.",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai", key_env="GEMINI_API_KEY",
        key_url="https://aistudio.google.com/apikey",
        chat="gemini-3.8-flash", vision="gemini-3.8-flash"),
    Provider(
        "openrouter", "OpenRouter — un compte, beaucoup de modèles",
        "Choisis le modèle dans la case « Modèle ». Certains finissent par « :free » (gratuits et limités).",
        base_url="https://openrouter.ai/api/v1", key_env="OPENROUTER_API_KEY",
        key_url="https://openrouter.ai/keys", chat="openai/gpt-oss-120b"),
    Provider(
        "ollama", "Ollama — IA sur ce PC (experts)",
        "Gratuit et privé, mais lourd : à éviter pendant que Star Citizen tourne. Installe Ollama puis "
        "télécharge le modèle indiqué.",
        base_url="http://localhost:11434/v1", key_url="https://ollama.com/download", chat="qwen3.5:9b"),
    Provider(
        "custom", "Autre service compatible OpenAI",
        "Indique l'adresse (qui finit souvent par /v1), le modèle et la clé si le service en demande une.",
        key_env="CUSTOM_API_KEY"),
)}

KEY_NAMES = tuple(dict.fromkeys(["GROQ_API_KEY"] + [p.key_env for p in PROVIDERS.values() if p.key_env]))


def current_id(cfg: dict | None = None) -> str:
    cfg = config.load() if cfg is None else cfg
    pid = cfg.get("ai_provider") or DEFAULT
    return pid if pid in PROVIDERS else DEFAULT


def current(cfg: dict | None = None) -> Provider:
    return PROVIDERS[current_id(cfg)]


def chat_model(cfg: dict | None = None) -> str:
    cfg = config.load() if cfg is None else cfg
    return (cfg.get("ai_model") or "").strip() or current(cfg).chat


def vision_model(cfg: dict | None = None) -> str:
    """Modèle qui lit les images ; vide si ce service n'en propose pas."""
    cfg = config.load() if cfg is None else cfg
    p = current(cfg)
    if p.id in ("custom", "openrouter", "ollama"):
        return chat_model(cfg)   # le modèle choisi : à lui de savoir lire les images
    return p.vision


def base_url(cfg: dict | None = None) -> str:
    cfg = config.load() if cfg is None else cfg
    p = current(cfg)
    if p.id == "custom":
        return (cfg.get("ai_base_url") or "").strip().rstrip("/")
    return p.base_url
