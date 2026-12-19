"""
Empaquete le dossier xeneon_widget/ en archive Corsair .icuewidget (format ZIP).
Usage: python package_widget.py
"""
import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
WIDGET_DIR = ROOT / "xeneon_widget"
OUTPUT_FILE = ROOT / "aria-dashboard.icuewidget"


def build_icuewidget() -> Path:
    if not WIDGET_DIR.exists():
        raise FileNotFoundError(f"Dossier source introuvable : {WIDGET_DIR}")

    with zipfile.ZipFile(OUTPUT_FILE, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(WIDGET_DIR):
            for f in sorted(files):
                full_path = Path(root) / f
                arcname = full_path.relative_to(WIDGET_DIR).as_posix()
                zf.write(full_path, arcname)
                print(f"  + {arcname} ({full_path.stat().st_size:,} octets)")

    print(f"\nArchive générée avec succès : {OUTPUT_FILE} ({OUTPUT_FILE.stat().st_size:,} octets)")
    return OUTPUT_FILE


if __name__ == "__main__":
    build_icuewidget()
