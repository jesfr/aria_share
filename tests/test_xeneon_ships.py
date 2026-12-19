import json
import zipfile
from pathlib import Path
import pytest


def test_ship_catalog_and_images_exist():
    catalog_path = Path("xeneon_widget/images/ships/catalog.json")
    assert catalog_path.exists(), "catalog.json manquant"

    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert len(catalog) >= 90, "Le catalogue doit contenir au moins 90 entrées"

    ships_dir = catalog_path.parent
    for alias, filename in catalog.items():
        img_path = ships_dir / filename
        assert img_path.exists(), f"Image {filename} manquante pour l'alias {alias}"
        assert img_path.stat().st_size > 1000, f"Image {filename} anormalement petite"


def test_xeneon_html_dynamic_ship_support():
    html_path = Path("xeneon_widget/index.html")
    assert html_path.exists()
    html = html_path.read_text(encoding="utf-8")

    assert 'id="shipSilhouetteDefault"' in html
    assert 'id="shipSilhouetteImg"' in html
    assert "SHIP_CATALOG" in html
    assert "resolveShipImage" in html


def test_overlay_status_reports_ship():
    from ui.overlay import OverlayWindow

    # Vérifie que le code de _xeneon_status inclut "ship"
    import inspect
    source = inspect.getsource(OverlayWindow._xeneon_status)
    assert '"ship":' in source


def test_icuewidget_archive_contains_ships(tmp_path, monkeypatch):
    # L'archive n'est pas versionnée : le test la fabrique, hors du projet
    import package_widget
    monkeypatch.setattr(package_widget, "OUTPUT_FILE", tmp_path / "aria-dashboard.icuewidget")
    widget_zip = package_widget.build_icuewidget()

    with zipfile.ZipFile(widget_zip, "r") as zf:
        names = zf.namelist()
        assert "images/ships/catalog.json" in names
        assert "images/ships/gladius.png" in names
        assert "images/ships/f8.png" in names
        assert "images/ships/sabre_raven.png" in names
        assert "images/ships/hercules.png" in names
