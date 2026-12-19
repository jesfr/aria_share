import json
import os
import shutil
from pathlib import Path

CONFIG_FILE = Path(__file__).parent.parent / "config.json"
PROJECT_DIR = Path(__file__).parent.parent

_defaults = {
    "hotkey": "f13",
    "capture_hotkey": "f14",
    "capture_monitor": 1,
    "screenshot_folder": "C:\\Program Files\\Roberts Space Industries\\StarCitizen\\LIVE\\screenshots",
    "gamelog_path": "C:\\Program Files\\Roberts Space Industries\\StarCitizen\\LIVE\\Game.log",
    "knowledge_db_path": "",  # vide = data_dir()/knowledge.db
    "data_dir": "",           # vide = <projet>/data
    "local_whisper_prefilter": False,  # session AM : pre-filtre STT local optionnel (faster-whisper)
    "xeneon_bridge_enabled": False,  # session AP : pont HTTP local pour le widget Xeneon Edge (off par defaut)
    "xeneon_bridge_port": 8765,
    "telemetry_enabled": True,   # lecture de la telemetrie officielle (core/telemetry)
    "telemetry_port": 2942,      # doit correspondre a grpc.client.server.port du jeu
    "telemetry_passphrase": "",  # « Game Telemetry Passphrase » du menu du jeu (secret)
    "alert_shields_warn": 50, "alert_shields_crit": 20,
    "alert_hull_warn": 75, "alert_hull_crit": 40,
    "alert_h2_warn": 25, "alert_h2_crit": 10,
    "alert_qt_warn": 20, "alert_qt_crit": 10,
    "alert_decoy_warn": 5, "alert_noise_warn": 2,
    "alert_health_warn": 50, "alert_oxygen_warn": 25,
    "alert_missile": True,
    "self_destruct_ships": {},   # durees choisies par vaisseau {nom: secondes}
    "game_resolution": [5120, 1440],  # retrouve l'ecran du jeu pour la capture
    "starhead_enabled": True,    # outils sc_* StarHead (MCP en ligne, core/starhead.py)
    "joystick_binding": None,
    "joystick_binding_2": None,
}

def load() -> dict:
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            return {**_defaults, **data}
        except Exception:
            pass
    return dict(_defaults)

def save(cfg: dict):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def resolve_capture_monitor(sct_monitors: list) -> int:
    """
    Index mss du moniteur de capture. Priorite a la correspondance par
    RESOLUTION (config.json::game_resolution, ex. [5120,1440]) plutot qu'a
    l'index brut de capture_monitor : l'index mss change a chaque
    reconnexion ou mise a jour pilote, pas la resolution du moniteur de jeu.
    Fallback sur capture_monitor si aucune ou plusieurs correspondances.
    `sct_monitors` : liste `mss.mss().monitors` (index 0 = tous combines,
    exclu de la recherche).
    """
    ref = load().get("game_resolution")
    if ref and len(ref) == 2:
        w, h = ref
        matches = [i for i, m in enumerate(sct_monitors)
                  if i > 0 and m.get("width") == w and m.get("height") == h]
        if len(matches) == 1:
            return matches[0]
    return load().get("capture_monitor", 1)


# ── Dossier données (dans le projet, session AO) ────────────────────────────
# Les données runtime (logs, bases SQLite, caches) vivent dans le dossier
# projet lui-même (`data/`, git-ignoré). Auparavant placées hors OneDrive
# (%LOCALAPPDATA%\StarAI) pour eviter la synchro de gros fichiers changeants
# -- choix abandonne (session AO) : usage strictement personnel, la synchro
# OneDrive de ces fichiers n'est pas un probleme a resoudre cote code, et les
# avoir dans le projet les rend directement accessibles pour l'analyse/debug
# sans etape de copie manuelle.

# Fichiers/dossiers données à migrer vers data_dir() (session AO : depuis
# l'ancien %LOCALAPPDATA%\StarAI, avant ca depuis la racine projet)
_LEGACY_DATA = [
    "aria.log",
    "aria.log.1",
    "aria.log.2",
    "aria.log.3",
    "hud_learning.db",   # v1 : conserve pour la migration
    "sc_prices.db",
    "knowledge.db",
    "knowledge.db-journal",
    "usage.json",
    ".rsi_cache",
    "tts_cache",
    "piper_voices",
]


def data_dir() -> Path:
    """Dossier données de l'app. Créé si absent."""
    custom = load().get("data_dir", "")
    if custom:
        d = Path(custom)
    else:
        d = PROJECT_DIR / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_path(name: str) -> Path:
    """Chemin d'un fichier de données (dans data_dir)."""
    return data_dir() / name


def migrate_legacy_data(src_dir: Path | None = None) -> list[str]:
    """
    Déplace les données historiques vers data_dir() -- par défaut depuis
    l'ancien emplacement %LOCALAPPDATA%\\StarAI (session AO : data_dir()
    est repassé dans le projet ; avant ça, cette même fonction migrait
    depuis la racine projet vers %LOCALAPPDATA%\\StarAI, sens inverse).
    - destination absente  -> déplacement simple
    - destination existante -> l'ancien devient '<nom>.legacy' dans data_dir
      (aucune perte)
    Un fichier verrouillé (app déjà lancée) est ignoré : retenté au prochain
    démarrage. Retourne la liste des éléments migrés.
    """
    if src_dir is None:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        src_dir = Path(local) / "StarAI"
    dest_dir = data_dir()
    moved: list[str] = []
    for name in _LEGACY_DATA:
        src = src_dir / name
        if not src.exists():
            continue
        dest = dest_dir / name
        try:
            if dest.exists():
                legacy = dest_dir / f"{name}.legacy"
                if legacy.exists():
                    if legacy.is_dir():
                        shutil.rmtree(legacy)
                    else:
                        legacy.unlink()
                shutil.move(str(src), str(legacy))
                moved.append(f"{name} -> {name}.legacy")
            else:
                shutil.move(str(src), str(dest))
                moved.append(name)
        except OSError:
            # verrouillé (app en cours ?) — on réessaiera au prochain lancement
            pass
    return moved
