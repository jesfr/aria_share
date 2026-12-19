"""
Pré-génère en Kokoro les phrases d'alerte de la télémétrie et les met en cache
(config.data_dir()/tts_cache) : annonce immédiate et aucune charge CPU pendant
le combat. Une phrase absente du cache est simplement générée en direct.

Usage :
    python tools/pregenerate_tts.py           # génère les phrases manquantes
    python tools/pregenerate_tts.py --force   # régénère tout le cache
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np
from core import voice
from core.telemetry import alerts


def collect_fixed_phrases() -> set[str]:
    """Toutes les phrases que le moteur d'alertes peut prononcer."""
    snap = {
        "vehicle": {"shields": {"faces": dict.fromkeys(alerts._FACE_PHRASES, 0)},
                    "hull": 0, "h2": 0, "qt": 0},
        "weapons": {"decoy": 0, "noise": 0},
        "actor": {"health": 0, "oxygen": 0},
    }
    phrases = {"Alerte missile !"}
    for _zone, _value, levels, _count in alerts._conditions(snap, alerts.DEFAULTS).values():
        phrases.update(phrase for _level, _limit, phrase, _gravite in levels)
    return phrases


async def _generate_one(text: str, force: bool) -> bool:
    """Retourne True si (re)generee, False si deja en cache et pas --force."""
    path = voice._tts_cache_dir() / f"{voice._tts_cache_key(text)}.npy"
    if path.exists() and not force:
        return False
    audio = await voice._kokoro_generate(text)
    np.save(path, audio)
    return True


async def main_async(force: bool):
    phrases = sorted(collect_fixed_phrases())
    print(f"{len(phrases)} phrase(s) fixe(s) trouvee(s).")
    generated = 0
    for i, text in enumerate(phrases, 1):
        did = await _generate_one(text, force)
        print(f"  [{i}/{len(phrases)}] {'generee' if did else 'deja en cache'}: {text!r}")
        generated += did
    print(f"\n{generated} phrase(s) generee(s), {len(phrases) - generated} deja en cache.")
    print(f"Cache : {voice._tts_cache_dir()}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="Regenere meme les phrases deja en cache")
    args = ap.parse_args()
    asyncio.run(main_async(args.force))


if __name__ == "__main__":
    main()
