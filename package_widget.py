"""
Empaquete les widgets Xeneon Edge en archives Corsair .icuewidget (format ZIP) :
ARIA (xeneon_widget/) et CLAVIS (clavis/icue-widget/).
Usage: python package_widget.py
"""
import os
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
WIDGET_DIR = ROOT / "xeneon_widget"
OUTPUT_FILE = ROOT / "aria-share.icuewidget"
CLAVIS_DIR = ROOT / "clavis" / "icue-widget"
CLAVIS_FILE = ROOT / "clavis-hotas-share.icuewidget"


def build_icuewidget(source: Path | None = None, output: Path | None = None) -> Path:
    source, output = source or WIDGET_DIR, output or OUTPUT_FILE
    if not source.exists():
        raise FileNotFoundError(f"Dossier source introuvable : {source}")

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(source):
            dirs[:] = [d for d in dirs if d != "dist"]
            for f in sorted(files):
                full_path = Path(root) / f
                zf.write(full_path, full_path.relative_to(source).as_posix())

    print(f"Widget prêt : {output.name} ({output.stat().st_size:,} octets)")
    return output


if __name__ == "__main__":
    build_icuewidget()
    build_icuewidget(CLAVIS_DIR, CLAVIS_FILE)
