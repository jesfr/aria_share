import json
import os
from pathlib import Path

CONFIG_FILE = Path(__file__).parent.parent / "config.json"
PROJECT_DIR = Path(__file__).parent.parent

_defaults = {
    "hotkey": "f17",
    "capture_hotkey": "f18",
    "capture_monitor": 1,
    "screenshot_folder": "C:\\Program Files\\Roberts Space Industries\\StarCitizen\\LIVE\\screenshots",
    "gamelog_path": "C:\\Program Files\\Roberts Space Industries\\StarCitizen\\LIVE\\Game.log",
    "knowledge_db_path": "",  # vide = data_dir()/knowledge.db
    "data_dir": "",           # vide = <projet>/data
    "ai_provider": "groq",    # service d'IA (core/providers.py)
    "ai_model": "",           # vide = modele conseille du service
    "ai_base_url": "",        # service « compatible OpenAI » personnalise
    "stt_engine": "auto",     # voix -> texte : auto | local | groq
    "local_whisper_model": "small",  # tiny | base | small | medium
    "local_whisper_prefilter": False,  # session AM : pre-filtre STT local optionnel (faster-whisper)
    "xeneon_bridge_enabled": False,  # session AP : pont HTTP local pour le widget Xeneon Edge (off par defaut)
    "xeneon_bridge_port": 8865,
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

def load_defaults() -> dict:
    return dict(_defaults)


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
# Les données (journaux, bases, caches) restent dans `data/`, ignoré par Git.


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
