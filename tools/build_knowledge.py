r"""
Ingestion des données SC dans knowledge.db (SQLite FTS5).

Usage :
    python tools/build_knowledge.py [dossier_source] [--db chemin_db] [--chunk 1000]

Par defaut :
    dossier_source = C:\chemin\vers\sc_data\readable
    db             = data_dir()/knowledge.db  (<projet>/data par defaut)
    chunk          = 1000 caracteres max par fragment

Le script accepte n'importe quel dossier contenant des .txt ou .md
(wiki exportes, patch notes, etc.) -- relancer pour enrichir la base.

Filtres appliques :
  - Blacklist de fichiers manifestement inutiles (dumps d'entites XML)
  - Seuil de taille : fichiers > MAX_FILE_MB ignores
  - Ratio lettres < 0.40 : fragment rejete (dump numerique)
  - Contient >= 3 GUIDs : fragment rejete
  - Valeurs toutes "@LOC_..." ou "__champ" : fragment rejete (pur header)
  - Dedoublonnage exact par hash MD5
"""
import sys, os, re, sqlite3, argparse, time, hashlib
from pathlib import Path

_DEFAULT_SRC = r"C:\chemin\vers\sc_data\readable"

def _default_db() -> str:
    """Chemin par défaut : config.json::knowledge_db_path ou data_dir()."""
    try:
        sys.path.insert(0, str(Path(__file__).parent.parent))
        from core import config as _cfg
        cfg = _cfg.load()
        if cfg.get("knowledge_db_path"):
            return cfg["knowledge_db_path"]
        return str(_cfg.data_path("knowledge.db"))
    except Exception:
        return str(Path(__file__).parent.parent / "knowledge.db")

# ── Filtres fichiers ─────────────────────────────────────────────────────────

MAX_FILE_MB = 10  # fichiers > 10 Mo ignorés (après blacklist)

# Fichiers manifestement inutiles : dumps XML d'entités sans texte lisible
_BLACKLIST = {
    "EntityClassDefinition", "BuildingBlocks_Canvas", "BuildingBlocks_Style",
    "other", "characters", "human", "doors", "carryables", "usables",
    "ships", "weapons", "Tag",
    "WeaponProceduralClip", "WeaponProceduralRecoilConfigDef", "ProcBreathingCurve",
    "AIPerceptionProfile", "JumpDriveFlightParams", "SVibrationVehicleDef",
    "WeaponProceduralAnimation", "SBezierCurveRecord", "ProceduralAnimation",
    "shopdisplays", "actormovables", "prop", "lootables", "storagecage",
    "storage", "gameplayinteractables", "flair", "Camera", "TintPaletteTree",
    "SLoadoutAssortment",
}

# ── Filtres fragments ────────────────────────────────────────────────────────

_RE_RECORD = re.compile(r"^={3,}\s+(.+?)\s+={3,}\s*$", re.MULTILINE)
_RE_GUID   = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}", re.I)


def _letter_ratio(text: str) -> float:
    letters = sum(1 for c in text if c.isalpha())
    return letters / max(len(text.strip()), 1)


def _is_pure_header(text: str) -> bool:
    """Vrai si toutes les valeurs sont vides, @LOC_ ou __champ (aucune donnée utile)."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    candidates = [l for l in lines if not l.startswith("__") and not l.startswith("[") and ":" in l]
    real = [l for l in candidates
            if l.split(":", 1)[1].strip() and not l.split(":", 1)[1].strip().startswith("@")]
    return len(real) == 0


def _keep_fragment(frag: str) -> bool:
    frag = frag.strip()
    if len(frag) < 30:
        return False
    if _letter_ratio(frag) < 0.40:
        return False
    if len(_RE_GUID.findall(frag)) >= 3:
        return False
    if _is_pure_header(frag):
        return False
    return True


# ── Découpage ────────────────────────────────────────────────────────────────

def _split_records(text: str) -> list[tuple[str, str]]:
    matches = list(_RE_RECORD.finditer(text))
    if not matches:
        return [("(sans titre)", text.strip())]
    records = []
    for i, m in enumerate(matches):
        title = m.group(1).strip()
        start = m.end()
        end   = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body  = text[start:end].strip()
        if body:
            records.append((title, body))
    return records


def _chunk(content: str, size: int) -> list[str]:
    if len(content) <= size:
        return [content]
    chunks, buf = [], ""
    for line in content.splitlines(keepends=True):
        if len(buf) + len(line) > size and buf:
            chunks.append(buf.rstrip())
            buf = ""
        buf += line
    if buf.strip():
        chunks.append(buf.rstrip())
    return chunks or [content[:size]]


# ── Build ────────────────────────────────────────────────────────────────────

def build(src_folder: str, db_path: str, chunk_size: int = 1000):
    src = Path(src_folder)
    files = sorted(src.rglob("*.txt")) + sorted(src.rglob("*.md"))
    if not files:
        print(f"Aucun fichier .txt/.md dans {src}")
        return

    db = Path(db_path)
    db.parent.mkdir(parents=True, exist_ok=True)
    # Supprime l'ancien fichier pour repartir proprement (évite les shadow tables FTS5 gonflées)
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db_path)
    cur = con.cursor()
    cur.executescript("""
        CREATE VIRTUAL TABLE docs USING fts5(source, title, content, tokenize='unicode61');
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """)

    total_chunks = 0
    rej_bl = rej_size = rej_filter = rej_dup = 0
    seen_hashes: set[str] = set()
    t0 = time.time()

    for i, fpath in enumerate(files, 1):
        if fpath.stem in _BLACKLIST:
            rej_bl += 1
            continue
        if fpath.stat().st_size > MAX_FILE_MB * 1_048_576:
            rej_size += 1
            continue

        source = f"{src.name}/{fpath.stem}"
        try:
            text = fpath.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            print(f"  SKIP {fpath.name}: {e}")
            continue

        rows = []
        for title, body in _split_records(text):
            for fragment in _chunk(body, chunk_size):
                fragment = fragment.strip()
                if not _keep_fragment(fragment):
                    rej_filter += 1
                    continue
                h = hashlib.md5(fragment.encode()).hexdigest()
                if h in seen_hashes:
                    rej_dup += 1
                    continue
                seen_hashes.add(h)
                rows.append((source, title, fragment))

        if rows:
            cur.executemany("INSERT INTO docs(source, title, content) VALUES (?,?,?)", rows)
            total_chunks += len(rows)

        if i % 100 == 0 or i == len(files):
            elapsed = time.time() - t0
            print(f"  [{i}/{len(files)}] {total_chunks:,} fragments gardés  ({elapsed:.0f}s)")

    cur.execute("INSERT OR REPLACE INTO meta VALUES ('source_folder', ?)", (str(src),))
    cur.execute("INSERT OR REPLACE INTO meta VALUES ('built_at', datetime('now'))")
    cur.execute("INSERT OR REPLACE INTO meta VALUES ('chunk_size', ?)", (str(chunk_size),))
    cur.execute("INSERT OR REPLACE INTO meta VALUES ('blacklist', ?)",
                (",".join(sorted(_BLACKLIST)),))
    con.commit()
    con.close()

    elapsed = time.time() - t0
    db_mb = Path(db_path).stat().st_size / 1_048_576
    print(f"\nTerminé : {total_chunks:,} fragments conservés")
    print(f"  Rejetés blacklist : {rej_bl} fichiers")
    print(f"  Rejetés taille    : {rej_size} fichiers (> {MAX_FILE_MB} Mo)")
    print(f"  Rejetés filtres   : {rej_filter:,} fragments")
    print(f"  Doublons          : {rej_dup:,} fragments")
    print(f"Base : {db_path}")
    print(f"       {db_mb:.1f} Mo  en {elapsed:.0f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Ingère des .txt/.md dans knowledge.db (FTS5)")
    ap.add_argument("source", nargs="?", default=_DEFAULT_SRC, help="Dossier source")
    ap.add_argument("--db",    default=_default_db(),          help="Chemin knowledge.db")
    ap.add_argument("--chunk", type=int, default=1000,          help="Taille max fragment (chars)")
    args = ap.parse_args()

    print(f"Source : {args.source}")
    print(f"Base   : {args.db}")
    print(f"Chunk  : {args.chunk} chars")
    print(f"Blacklist : {len(_BLACKLIST)} types de fichiers ignorés\n")
    build(args.source, args.db, args.chunk)
