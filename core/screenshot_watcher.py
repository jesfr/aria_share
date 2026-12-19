import asyncio
import base64
import time
from pathlib import Path
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from dotenv import load_dotenv
from core.screen_parser import extract_screen_data, format_extraction
from core.local_db import upsert_commodities, upsert_equipment, upsert_ships, upsert_blueprints
load_dotenv()

_last_screenshot: Path | None = None
_last_analysis: str = ""
_pending_callback = None  # callable(path, analysis)
_screenshots_count: int = 0


def get_screenshots_count() -> int:
    return _screenshots_count


class _Handler(FileSystemEventHandler):
    def on_created(self, event):
        if event.is_directory:
            return
        path = Path(event.src_path)
        if path.suffix.lower() in (".png", ".jpg", ".jpeg"):
            # Small delay so the file is fully written
            time.sleep(0.5)
            asyncio.run_coroutine_threadsafe(
                _analyze_screenshot(path),
                _loop
            )

_loop = None
_observer = None


async def _analyze_screenshot(path: Path):
    global _last_screenshot, _last_analysis
    _last_screenshot = path

    if _pending_callback:
        _pending_callback("analyzing", str(path.name))

    try:
        # Extraction structurée via screen_parser
        data = await extract_screen_data(path)
        stype = data.get("screen_type", "other")
        location = data.get("location", "")

        # Sauvegarde en BDD locale selon le type
        if stype == "trading_terminal":
            entries = []
            for c in data.get("commodities", []):
                if c.get("name"):
                    entries.append({
                        "name":       c["name"],
                        "terminal":   location,
                        "location":   location,
                        "price_buy":  c.get("price_buy"),
                        "price_sell": c.get("price_sell"),
                    })
            if entries:
                upsert_commodities(entries)

        elif stype == "equipment_shop":
            entries = []
            for e in data.get("equipment", []):
                if e.get("name"):
                    entries.append({
                        "name":     e["name"],
                        "category": e.get("category"),
                        "shop":     location,
                        "location": location,
                        "price":    e.get("price"),
                    })
            if entries:
                upsert_equipment(entries)

        elif stype == "ship_dealer":
            entries = []
            for s in data.get("ships", []):
                if s.get("name"):
                    entries.append({
                        "name":     s["name"],
                        "shop":     location,
                        "location": location,
                        "price":    s.get("price"),
                    })
            if entries:
                upsert_ships(entries)

        elif stype in ("blueprint_shop", "fabrication_kiosk"):
            entries = []
            for b in data.get("blueprints", []):
                if b.get("name"):
                    entries.append({
                        "name":              b["name"],
                        "category":          b.get("category"),
                        "shop":              location,
                        "location":          location,
                        "price":             b.get("price"),
                        "tier":              b.get("tier"),
                        "fabrication_time":  b.get("fabrication_time"),
                        "ingredients":       b.get("ingredients", []),
                        "stats":             b.get("stats", []),
                    })
            if entries:
                upsert_blueprints(entries)

        global _screenshots_count
        _screenshots_count += 1

        # Formatage pour l'overlay
        display = format_extraction(data)
        if not display:
            display = data.get("summary", "Rien de notable détecté.")

        _last_analysis = display

        event = stype if stype in ("trading_terminal", "equipment_shop", "ship_dealer") else "screenshot_ready"
        if _pending_callback:
            _pending_callback(event, display)

    except Exception as e:
        _last_analysis = ""
        if _pending_callback:
            _pending_callback("screenshot_error", str(e))


def analyze(path: Path):
    """Analyse publique d'un screenshot (appelée par la hotkey de capture directe)."""
    if _loop is None:
        return
    asyncio.run_coroutine_threadsafe(_analyze_screenshot(path), _loop)


def get_last_context() -> str:
    """Returns the last screenshot analysis to inject into AI context."""
    if _last_analysis:
        return f"\n[Dernier screenshot analysé]\n{_last_analysis}\n"
    return ""


def clear_context():
    global _last_screenshot, _last_analysis
    _last_screenshot = None
    _last_analysis = ""


def start(folder: str, loop: asyncio.AbstractEventLoop, callback=None):
    global _loop, _observer, _pending_callback
    _loop = loop
    _pending_callback = callback

    # Tolérance multi-machine : le dossier peut être sur un lecteur absent
    # (ex: I:\ du PC de jeu). Dans ce cas on désactive le watcher sans crasher.
    try:
        path = Path(folder)
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)

        _observer = Observer()
        _observer.schedule(_Handler(), str(path), recursive=False)
        _observer.start()
    except OSError as e:
        from core.logger import log
        log("screenshot_watcher").warning(
            f"Dossier screenshots inaccessible ({folder}): {e} — watcher désactivé"
        )
        _observer = None


def stop():
    if _observer:
        _observer.stop()
        _observer.join()
