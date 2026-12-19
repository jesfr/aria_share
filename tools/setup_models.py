"""Télécharge les modèles de voix pendant l'installation, pour que le premier
lancement soit immédiat.

    python tools/setup_models.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _voice_of_aria():
    from core.voice import _get_kokoro
    list(_get_kokoro()("Bonjour.", voice="ff_siwis"))   # télécharge aussi le fichier de la voix


def _speech_recognition():
    from core.voice import _get_local_whisper
    _get_local_whisper()


def main() -> int:
    failures = 0
    for label, step in (("Voix d'ARIA (environ 330 Mo)", _voice_of_aria),
                        ("Reconnaissance vocale sur ce PC (environ 480 Mo)", _speech_recognition)):
        print(f"{label}...", flush=True)
        try:
            step()
            print("  prêt.")
        except Exception as e:
            failures += 1
            print(f"  échec ({type(e).__name__}).")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
