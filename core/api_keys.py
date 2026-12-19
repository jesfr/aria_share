"""Clés API de l'utilisateur : lues et écrites dans le fichier .env du projet.

Une clé n'est jamais réaffichée, journalisée ni envoyée au widget : on sait
seulement si elle est présente."""
from __future__ import annotations

import os
import re

from core import config

KEYS = ("ANTHROPIC_API_KEY", "GROQ_API_KEY")
_VALID = re.compile(r"[A-Za-z0-9_\-]{10,}")


def env_file():
    return config.PROJECT_DIR / ".env"


def missing() -> list[str]:
    return [k for k in KEYS if not os.environ.get(k)]


def save(values: dict[str, str]) -> list[str]:
    """Enregistre les clés non vides et les rend actives tout de suite.
    Lève ValueError (sans rien écrire) si l'une d'elles a une forme impossible."""
    new = {k: (values.get(k) or "").strip() for k in KEYS}
    new = {k: v for k, v in new.items() if v}
    for name, value in new.items():
        if not _VALID.fullmatch(value):
            raise ValueError(f"{name} : ce n'est pas une clé (espaces ou caractères inattendus).")
    if not new:
        return []
    path = env_file()
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    lines = [ln for ln in lines if ln.split("=", 1)[0].strip() not in new]
    lines += [f"{name}={value}" for name, value in new.items()]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    os.environ.update(new)
    _forget_clients()
    return list(new)


def _forget_clients():
    """Les clients déjà créés gardent l'ancienne clé : ils seront recréés."""
    from core import llm
    llm._client = None
    import sys
    voice = sys.modules.get("core.voice")
    if voice is not None:
        voice._groq = None
