"""
Système de logs ARIA — écrit dans <data_dir>/aria.log, rotation 5 Mo × 3
backups.
Usage: from core.logger import log
"""
import logging
from logging.handlers import RotatingFileHandler

from core import config

# Migration des données historiques (session AO : depuis l'ancien
# %LOCALAPPDATA%\StarAI vers data_dir() maintenant dans le projet) AVANT
# d'ouvrir le fichier de log au nouvel emplacement.
try:
    _moved = config.migrate_legacy_data()
except Exception:
    _moved = []

_LOG_FILE = config.data_path("aria.log")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        RotatingFileHandler(_LOG_FILE, maxBytes=5 * 1024 * 1024,
                            backupCount=3, encoding="utf-8"),
        logging.StreamHandler(),
    ]
)

if _moved:
    logging.getLogger("config").info(f"Migration données -> {config.data_dir()}: {_moved}")

# Silence les libs externes trop verbeuses
for _noisy in ("httpcore", "httpx", "anthropic._base_client", "asyncio", "urllib3",
               "groq._base_client", "groq._response"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

def log(name: str) -> logging.Logger:
    return logging.getLogger(name)
