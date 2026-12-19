"""
Système de logs ARIA — écrit dans <data_dir>/aria.log, rotation 5 Mo × 3
backups.
Usage: from core.logger import log
"""
import logging
from logging.handlers import RotatingFileHandler

from core import config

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

# Silence les libs externes trop verbeuses
for _noisy in ("httpcore", "httpx", "anthropic._base_client", "asyncio", "urllib3",
               "groq._base_client", "groq._response"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

def log(name: str) -> logging.Logger:
    return logging.getLogger(name)
