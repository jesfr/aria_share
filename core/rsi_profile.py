"""
Lookup de profil RSI (robertsspaceindustries.com/citizens/<handle>).
Cache JSON 24h dans .rsi_cache/.
Port Python du scraper PHP CitizenV2.
"""
import re, json, httpx
from pathlib import Path
from datetime import datetime
from core import config
from core.logger import log

_log = log("rsi_profile")

_CACHE_DIR = config.data_path(".rsi_cache")
_CACHE_TTL = 86400  # 24h
_TIMEOUT   = 5.0
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0 Safari/537.36"
)
_HEADERS = {
    "User-Agent":      _UA,
    "Accept":          "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,fr;q=0.8",
    "Cache-Control":   "no-cache",
    "DNT":             "1",
}


# ── Cache ─────────────────────────────────────────────────────────────────────

def _cache_path(handle: str) -> Path:
    return _CACHE_DIR / f"citizen_{handle.lower()}.json"


def _cache_read(handle: str) -> dict | None:
    p = _cache_path(handle)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        fetched = datetime.fromisoformat(data.get("_fetched_at", "2000-01-01"))
        if (datetime.now() - fetched).total_seconds() > _CACHE_TTL:
            return None
        _log.debug(f"Cache hit: {handle}")
        return data
    except Exception:
        return None


def _cache_write(handle: str, data: dict):
    _CACHE_DIR.mkdir(exist_ok=True)
    _cache_path(handle).write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


# ── Anti-bot ──────────────────────────────────────────────────────────────────

def _looks_like_protection(html: str) -> bool:
    t = html.lower()
    return (
        "attention required" in t
        or "just a moment"   in t
        or "cf-chl"          in t
        or bool(re.search(r'\brequire_captcha\b\s*:\s*(1|true)', t))
    )


# ── Parsing ───────────────────────────────────────────────────────────────────

def _strip_tags(html: str) -> str:
    return re.sub(r'[ \t]+', ' ', re.sub(r'<[^>]+>', ' ', html))


def _parse_overview(html: str) -> dict:
    out = {k: None for k in (
        "display_name", "handle", "main_org_name", "org_sid", "org_rank",
        "enlisted_date", "location", "fluency", "uee_record_id",
    )}

    # og:title : "Display | Handle - OrgName | SID (Rank)"
    m = re.search(r'og:title[^>]*content="([^"]+)"', html)
    og = m.group(1) if m else ""
    if og:
        m2 = re.match(
            r'\s*(?P<display>[^|]+)\|\s*(?P<handle>[^-]+?)\s*-\s*(?P<orgname>[^|]+)'
            r'\|\s*(?P<sid>[A-Z0-9_-]{2,})\s*\((?P<rank>[^)]+)\)',
            og,
        )
        if m2:
            out["display_name"]  = m2.group("display").strip()
            out["handle"]        = m2.group("handle").strip()
            out["main_org_name"] = m2.group("orgname").strip()
            out["org_sid"]       = m2.group("sid").strip()
            out["org_rank"]      = m2.group("rank").strip()
        else:
            # Handle seul
            m3 = re.search(r'\|\s*([A-Za-z0-9_-]{2,32})\s*-', og)
            if m3:
                out["handle"] = m3.group(1)

    text = _strip_tags(html)

    if not out["handle"]:
        m = re.search(r'Handle\s+name\s+([^\r\n]+)', text)
        if m: out["handle"] = m.group(1).strip()

    if not out["display_name"]:
        m = re.search(r'<title>([^|<]+)', html)
        if m: out["display_name"] = m.group(1).strip()

    m = re.search(r'UEE\s+Citizen\s+Record\s+#(\d+)', text)
    if m: out["uee_record_id"] = m.group(1)

    m = re.search(r'Enlisted\s+([A-Za-z]{3,}\s+\d{1,2},\s+\d{4})', text)
    if m: out["enlisted_date"] = m.group(1).strip()

    m = re.search(r'Location\s+([^\r\n]{2,60})', text)
    if m: out["location"] = m.group(1).strip()

    m = re.search(r'Fluency\s+([^\r\n]{2,40})', text)
    if m: out["fluency"] = m.group(1).strip()

    if not out["main_org_name"]:
        m = re.search(r'Main\s*organization.*?<a [^>]*>([^<]+)</a>', html, re.IGNORECASE | re.DOTALL)
        if m: out["main_org_name"] = re.sub(r'\s+', ' ', m.group(1)).strip()

    if not out["org_sid"]:
        m = re.search(r'Spectrum\s+Identification\s+\(SID\)\s+([A-Z0-9_-]{2,})', text)
        if m: out["org_sid"] = m.group(1).strip()

    return out


def _parse_orgs(html: str) -> dict:
    out = {"members_count": None, "archetype": None,
           "primary_activity": None, "secondary_activity": None}
    text = _strip_tags(html)

    m = re.search(r'(\d[\d,]+)\s*members', text, re.IGNORECASE)
    if m: out["members_count"] = int(m.group(1).replace(",", ""))

    m = re.search(r'Archetype\s+([^\r\n]{2,40})', text)
    if m: out["archetype"] = m.group(1).strip()

    m = re.search(r'Prim\.\s*Activity\s+([^\r\n]{2,40})', text)
    if m: out["primary_activity"] = m.group(1).strip()

    m = re.search(r'Sec\.\s*Activity\s+([^\r\n]{2,40})', text)
    if m: out["secondary_activity"] = m.group(1).strip()

    return out


# ── API publique ──────────────────────────────────────────────────────────────

def lookup(handle: str) -> dict | None:
    """
    Retourne le profil RSI du joueur, None si inexistant/PNJ/erreur réseau.
    Bloquant — appeler depuis asyncio.to_thread() ou un thread dédié.
    """
    handle = handle.strip()
    if not re.match(r'^[A-Za-z0-9_-]{2,32}$', handle):
        return None

    cached = _cache_read(handle)
    if cached:
        return cached

    try:
        with httpx.Client(timeout=_TIMEOUT, follow_redirects=True, headers=_HEADERS) as client:
            overview_html = None
            for url in [
                f"https://robertsspaceindustries.com/en/citizens/{handle}",
                f"https://robertsspaceindustries.com/citizens/{handle}",
            ]:
                try:
                    r = client.get(url)
                    if r.status_code == 404:
                        _log.debug(f"lookup {handle}: 404 (PNJ ou inconnu)")
                        return None
                    if r.status_code == 200 and not _looks_like_protection(r.text):
                        overview_html = r.text
                        break
                except httpx.RequestError:
                    continue

            if not overview_html:
                _log.warning(f"lookup {handle}: pas de réponse valide")
                return None

            org_html = ""
            try:
                r2 = client.get(
                    f"https://robertsspaceindustries.com/en/citizens/{handle}/organizations"
                )
                if r2.status_code == 200 and not _looks_like_protection(r2.text):
                    org_html = r2.text
            except Exception:
                pass

    except Exception as e:
        _log.error(f"lookup {handle}: {e}")
        return None

    overview = _parse_overview(overview_html)
    orgs     = _parse_orgs(org_html) if org_html else {}

    result = {
        "_fetched_at":      datetime.now().isoformat(),
        "handle":           overview.get("handle") or handle,
        "display_name":     overview.get("display_name"),
        "org_name":         overview.get("main_org_name"),
        "org_sid":          overview.get("org_sid"),
        "org_rank":         overview.get("org_rank"),
        "enlisted":         overview.get("enlisted_date"),
        "location":         overview.get("location"),
        "members_count":    orgs.get("members_count"),
        "archetype":        orgs.get("archetype"),
        "primary_activity": orgs.get("primary_activity"),
    }

    if overview.get("handle") or overview.get("display_name"):
        _cache_write(handle, result)
        _log.info(f"lookup {handle}: org={result['org_name']} membres={result['members_count']}")

    return result


def format_for_tts(data: dict) -> str:
    """Résumé compact pour la synthèse vocale (< 2 phrases)."""
    if not data:
        return ""
    parts = []
    if data.get("org_name"):
        p = f"org {data['org_name']}"
        if data.get("members_count"):
            p += f", {data['members_count']} membres"
        if data.get("archetype"):
            p += f", {data['archetype'].lower()}"
        parts.append(p)
    if data.get("primary_activity"):
        parts.append(data["primary_activity"].lower())
    return ", ".join(parts) if parts else "aucune organisation connue"
