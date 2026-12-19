"""
Base de données locale SQLite — prix scannés in-game via screenshots.
Capture : commodités trading, équipements, vaisseaux.
"""
import re
import sqlite3
import json
from pathlib import Path
from datetime import datetime

from core import config

DB_PATH = config.data_path("sc_prices.db")

_RE_DURATION = re.compile(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?\s*(?:(\d+)\s*s)?", re.IGNORECASE)


def _parse_duration_s(text) -> int | None:
    """'13m 0s' -> 780, '1h 5m' -> 3900. None si vide/illisible."""
    if not text or not isinstance(text, str):
        return None
    m = _RE_DURATION.search(text)
    if not m or not any(m.groups()):
        return None
    h, mi, s = (int(g) if g else 0 for g in m.groups())
    total = h * 3600 + mi * 60 + s
    return total or None


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS commodities (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            terminal    TEXT,
            location    TEXT,
            price_buy   INTEGER,
            price_sell  INTEGER,
            scanned_at  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS equipment (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            category    TEXT,
            shop        TEXT,
            location    TEXT,
            price       INTEGER,
            scanned_at  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS ships (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL,
            shop        TEXT,
            location    TEXT,
            price       INTEGER,
            scanned_at  TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS blueprints (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            name                TEXT NOT NULL,
            category            TEXT,
            shop                TEXT,
            location            TEXT,
            price               INTEGER,
            tier                INTEGER,
            fabrication_time_s  INTEGER,
            scanned_at          TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS blueprint_ingredients (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            blueprint_id  INTEGER NOT NULL REFERENCES blueprints(id) ON DELETE CASCADE,
            slot          TEXT,
            ingredient    TEXT NOT NULL,
            quantity      REAL,
            unit          TEXT,
            available     TEXT
        );

        CREATE TABLE IF NOT EXISTS blueprint_stats (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            blueprint_id  INTEGER NOT NULL REFERENCES blueprints(id) ON DELETE CASCADE,
            attribute     TEXT NOT NULL,
            base_value    REAL,
            enhanced_value REAL,
            delta         TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_comm_name  ON commodities(name);
        CREATE INDEX IF NOT EXISTS idx_equip_name ON equipment(name);
        CREATE INDEX IF NOT EXISTS idx_ship_name  ON ships(name);
        CREATE INDEX IF NOT EXISTS idx_bp_name    ON blueprints(name);
        """)
        _migrate_columns(c)


def _migrate_columns(c: sqlite3.Connection):
    """
    Ajoute les colonnes manquantes sur une base existante (CREATE TABLE IF NOT
    EXISTS ne modifie pas un schéma déjà en place). Idempotent.
    """
    existing = {row["name"] for row in c.execute("PRAGMA table_info(blueprints)")}
    if "tier" not in existing:
        c.execute("ALTER TABLE blueprints ADD COLUMN tier INTEGER")
    if "fabrication_time_s" not in existing:
        c.execute("ALTER TABLE blueprints ADD COLUMN fabrication_time_s INTEGER")

    existing_ing = {row["name"] for row in c.execute("PRAGMA table_info(blueprint_ingredients)")}
    if "slot" not in existing_ing:
        c.execute("ALTER TABLE blueprint_ingredients ADD COLUMN slot TEXT")
    if "available" not in existing_ing:
        c.execute("ALTER TABLE blueprint_ingredients ADD COLUMN available TEXT")


def upsert_commodities(entries: list[dict]):
    """
    entries : [{"name", "terminal", "location", "price_buy", "price_sell"}, ...]
    Met à jour si même nom+terminal dans les dernières 24h, sinon insère.
    """
    now = datetime.utcnow().isoformat()
    with _conn() as c:
        for e in entries:
            existing = c.execute(
                """SELECT id FROM commodities
                   WHERE name=? AND terminal=?
                   AND datetime(scanned_at) > datetime('now', '-24 hours')""",
                (e.get("name"), e.get("terminal"))
            ).fetchone()
            if existing:
                c.execute(
                    """UPDATE commodities SET price_buy=?, price_sell=?, scanned_at=?
                       WHERE id=?""",
                    (e.get("price_buy"), e.get("price_sell"), now, existing["id"])
                )
            else:
                c.execute(
                    """INSERT INTO commodities (name, terminal, location, price_buy, price_sell, scanned_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (e.get("name"), e.get("terminal"), e.get("location"),
                     e.get("price_buy"), e.get("price_sell"), now)
                )


def upsert_equipment(entries: list[dict]):
    """entries : [{"name", "category", "shop", "location", "price"}, ...]"""
    now = datetime.utcnow().isoformat()
    with _conn() as c:
        for e in entries:
            existing = c.execute(
                """SELECT id FROM equipment WHERE name=? AND shop=?
                   AND datetime(scanned_at) > datetime('now', '-24 hours')""",
                (e.get("name"), e.get("shop"))
            ).fetchone()
            if existing:
                c.execute(
                    "UPDATE equipment SET price=?, scanned_at=? WHERE id=?",
                    (e.get("price"), now, existing["id"])
                )
            else:
                c.execute(
                    """INSERT INTO equipment (name, category, shop, location, price, scanned_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (e.get("name"), e.get("category"), e.get("shop"),
                     e.get("location"), e.get("price"), now)
                )


def upsert_ships(entries: list[dict]):
    """entries : [{"name", "shop", "location", "price"}, ...]"""
    now = datetime.utcnow().isoformat()
    with _conn() as c:
        for e in entries:
            existing = c.execute(
                """SELECT id FROM ships WHERE name=? AND shop=?
                   AND datetime(scanned_at) > datetime('now', '-24 hours')""",
                (e.get("name"), e.get("shop"))
            ).fetchone()
            if existing:
                c.execute(
                    "UPDATE ships SET price=?, scanned_at=? WHERE id=?",
                    (e.get("price"), now, existing["id"])
                )
            else:
                c.execute(
                    """INSERT INTO ships (name, shop, location, price, scanned_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (e.get("name"), e.get("shop"), e.get("location"),
                     e.get("price"), now)
                )


def upsert_blueprints(entries: list[dict]):
    """
    entries : [{
        "name", "category", "shop", "location", "price",
        "tier", "fabrication_time" (texte brut "13m 0s", converti en secondes),
        "ingredients": [{"name", "slot", "quantity", "unit", "available"}, ...],
        "stats": [{"attribute", "base_value", "enhanced_value", "delta"}, ...]
    }, ...]
    """
    now = datetime.utcnow().isoformat()
    with _conn() as c:
        for e in entries:
            if not e.get("name"):
                continue
            fab_s = _parse_duration_s(e.get("fabrication_time"))
            existing = c.execute(
                """SELECT id FROM blueprints WHERE name=? AND shop=?
                   AND datetime(scanned_at) > datetime('now', '-7 days')""",
                (e.get("name"), e.get("shop"))
            ).fetchone()
            if existing:
                bp_id = existing["id"]
                c.execute(
                    """UPDATE blueprints SET price=?, tier=?, fabrication_time_s=?, scanned_at=?
                       WHERE id=?""",
                    (e.get("price"), e.get("tier"), fab_s, now, bp_id)
                )
                c.execute("DELETE FROM blueprint_ingredients WHERE blueprint_id=?", (bp_id,))
                c.execute("DELETE FROM blueprint_stats WHERE blueprint_id=?", (bp_id,))
            else:
                cur = c.execute(
                    """INSERT INTO blueprints
                       (name, category, shop, location, price, tier, fabrication_time_s, scanned_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (e.get("name"), e.get("category"), e.get("shop"), e.get("location"),
                     e.get("price"), e.get("tier"), fab_s, now)
                )
                bp_id = cur.lastrowid

            for ing in e.get("ingredients", []):
                if ing.get("name"):
                    c.execute(
                        """INSERT INTO blueprint_ingredients
                           (blueprint_id, slot, ingredient, quantity, unit, available)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (bp_id, ing.get("slot"), ing["name"], ing.get("quantity"),
                         ing.get("unit"), ing.get("available"))
                    )

            for st in e.get("stats", []):
                if st.get("attribute"):
                    c.execute(
                        """INSERT INTO blueprint_stats
                           (blueprint_id, attribute, base_value, enhanced_value, delta)
                           VALUES (?, ?, ?, ?, ?)""",
                        (bp_id, st["attribute"], st.get("base_value"),
                         st.get("enhanced_value"), st.get("delta"))
                    )


def search_blueprints(query: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM blueprints WHERE name LIKE ? ORDER BY scanned_at DESC LIMIT 10",
            (f"%{query}%",)
        ).fetchall()
        results = []
        for r in rows:
            bp = dict(r)
            ings = c.execute(
                """SELECT slot, ingredient, quantity, unit, available
                   FROM blueprint_ingredients WHERE blueprint_id=?""",
                (bp["id"],)
            ).fetchall()
            bp["ingredients"] = [dict(i) for i in ings]
            stats = c.execute(
                """SELECT attribute, base_value, enhanced_value, delta
                   FROM blueprint_stats WHERE blueprint_id=?""",
                (bp["id"],)
            ).fetchall()
            bp["stats"] = [dict(s) for s in stats]
            results.append(bp)
    return results


def get_best_trade_routes(top_n: int = 5, max_age_days: int = 7) -> list[dict]:
    """Routes les plus rentables depuis les scans locaux (max_age_days jours)."""
    with _conn() as c:
        rows = c.execute("""
            SELECT name, terminal, location, price_buy, price_sell,
                   (price_sell - price_buy) AS margin, scanned_at
            FROM commodities
            WHERE price_buy > 0 AND price_sell > 0 AND price_sell > price_buy
              AND datetime(scanned_at) > datetime('now', ? || ' days')
            ORDER BY margin DESC
            LIMIT ?
        """, (f"-{max_age_days}", top_n)).fetchall()
    return [dict(r) for r in rows]


def search_equipment(query: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM equipment WHERE name LIKE ? ORDER BY scanned_at DESC LIMIT 10",
            (f"%{query}%",)
        ).fetchall()
    return [dict(r) for r in rows]


def search_ships(query: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM ships WHERE name LIKE ? ORDER BY scanned_at DESC LIMIT 10",
            (f"%{query}%",)
        ).fetchall()
    return [dict(r) for r in rows]


def get_stats() -> dict:
    with _conn() as c:
        n_comm  = c.execute("SELECT COUNT(*) FROM commodities").fetchone()[0]
        n_equip = c.execute("SELECT COUNT(*) FROM equipment").fetchone()[0]
        n_ships = c.execute("SELECT COUNT(*) FROM ships").fetchone()[0]
        last    = c.execute(
            """SELECT MAX(scanned_at) FROM (
               SELECT scanned_at FROM commodities
               UNION ALL SELECT scanned_at FROM equipment
               UNION ALL SELECT scanned_at FROM ships)"""
        ).fetchone()[0]
        n_bp    = c.execute("SELECT COUNT(*) FROM blueprints").fetchone()[0]
    return {"commodities": n_comm, "equipment": n_equip, "ships": n_ships,
            "blueprints": n_bp, "last_scan": last}


# Init au import
init_db()
