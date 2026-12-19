r"""
Recherche FTS5 dans knowledge.db.
La base est construite par tools/build_knowledge.py (exécution manuelle).
Chemin : config.json::knowledge_db_path ou data_dir()/knowledge.db.
"""
import os
import sqlite3
from pathlib import Path

_EXCERPT = 500


def _db_path() -> Path:
    """Résout le chemin de knowledge.db : config > data_dir."""
    from core import config as _cfg
    try:
        p = _cfg.load().get("knowledge_db_path", "")
        if p:
            return Path(p)
    except Exception:
        pass
    return _cfg.data_path("knowledge.db")


def _db_available() -> bool:
    p = _db_path()
    return p.exists() and p.stat().st_size > 4096


def search(query: str, top: int = 3) -> list[str]:
    """
    Recherche FTS5 dans la base de connaissance.
    Retourne jusqu'à `top` extraits formatés, ou [] si base absente/vide.
    """
    if not _db_available():
        return []

    try:
        con = sqlite3.connect(str(_db_path()))
        cur = con.cursor()
        cur.execute(
            """
            SELECT source, title, content
            FROM docs
            WHERE docs MATCH ?
            ORDER BY rank
            LIMIT ?
            """,
            (query, top),
        )
        rows = cur.fetchall()
        con.close()
    except sqlite3.OperationalError:
        return []

    results = []
    for source, title, content in rows:
        excerpt = content[:_EXCERPT].rstrip()
        if len(content) > _EXCERPT:
            excerpt += "…"
        results.append(f"[{source} / {title}]\n{excerpt}")
    return results


def is_available() -> bool:
    return _db_available()
