"""
Visualiseur de sc_prices.db — la base de donnees locale qu'ARIA remplit en
scannant vos screenshots en jeu (commodites, equipements, vaisseaux,
blueprints). Fenetre autonome, n'a pas besoin qu'ARIA tourne.

Usage :
    python tools/db_viewer.py
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QComboBox, QLineEdit, QTableWidget, QTableWidgetItem, QPushButton,
    QLabel, QSplitter, QAbstractItemView, QHeaderView,
)
from PyQt6.QtCore import Qt

from core import config

DB_PATH = config.data_path("sc_prices.db")

# label affiche -> (table, colonnes affichees dans l'ordre)
_TABLES: dict[str, tuple[str, list[str]]] = {
    "Commodites":  ("commodities", ["id", "name", "terminal", "location", "price_buy", "price_sell", "scanned_at"]),
    "Equipements": ("equipment",   ["id", "name", "category", "shop", "location", "price", "scanned_at"]),
    "Vaisseaux":   ("ships",       ["id", "name", "shop", "location", "price", "scanned_at"]),
    "Blueprints":  ("blueprints",  ["id", "name", "category", "shop", "location", "price", "tier", "fabrication_time_s", "scanned_at"]),
}
_NUMERIC_COLS = {"id", "price_buy", "price_sell", "price", "tier",
                 "fabrication_time_s", "quantity", "base_value", "enhanced_value"}

_STYLE = """
    QMainWindow, QWidget { background: #0a1420; color: #e0e0e0; }
    QLabel    { color: #c0c8d0; }
    QLineEdit, QComboBox {
        background:#0d1f33; border:1px solid #00c8ff44; border-radius:4px;
        color:#e0e0e0; padding:4px 8px; min-height:22px; }
    QPushButton { background:#0d2a40; border:1px solid #00c8ff66; border-radius:4px;
                  color:#00c8ff; padding:5px 12px; min-height:26px; }
    QPushButton:hover { background:#0d3a55; }
    QTableWidget { background:#0d1f33; border:1px solid #00c8ff33; gridline-color:#00c8ff22;
                   color:#e0e0e0; }
    QTableWidget::item:selected { background:#0d3a55; color:#00e5ff; }
    QHeaderView::section { background:#0a1420; color:#8aadcc; border:1px solid #00c8ff33;
                           padding:4px; }
"""


class _NumericItem(QTableWidgetItem):
    """Tri numerique correct (sinon '100' < '99' en tri texte)."""

    def __init__(self, value):
        super().__init__("" if value is None else str(value))
        self._value = value

    def __lt__(self, other):
        sv, ov = self._value, getattr(other, "_value", None)
        if sv is None:
            return True
        if ov is None:
            return False
        try:
            return float(sv) < float(ov)
        except (TypeError, ValueError):
            return str(sv) < str(ov)


def _make_item(col: str, value) -> QTableWidgetItem:
    if col in _NUMERIC_COLS:
        return _NumericItem(value)
    return QTableWidgetItem("" if value is None else str(value))


class DbViewer(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"ARIA — Base de donnees locale ({DB_PATH})")
        self.resize(1150, 680)
        self.setStyleSheet(_STYLE)
        self._init_ui()
        self._load_table()

    # =====================================================================
    def _init_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("Table :"))
        self._table_combo = QComboBox()
        self._table_combo.addItems(list(_TABLES.keys()))
        self._table_combo.currentIndexChanged.connect(self._load_table)
        top.addWidget(self._table_combo)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Filtrer par nom...")
        self._search.textChanged.connect(self._load_table)
        top.addWidget(self._search, 1)

        refresh_btn = QPushButton("Rafraichir")
        refresh_btn.clicked.connect(self._load_table)
        top.addWidget(refresh_btn)
        root.addLayout(top)

        self._count_lbl = QLabel("")
        self._count_lbl.setStyleSheet("color:#8aadcc; font-size:9pt;")
        root.addWidget(self._count_lbl)

        self._grid = QTableWidget()
        self._grid.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._grid.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._grid.setSortingEnabled(True)
        self._grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._grid.itemSelectionChanged.connect(self._on_selection_changed)

        self._detail_lbl = QLabel("Ingredients / stats du blueprint selectionne")
        self._detail_lbl.setStyleSheet("color:#8aadcc; font-size:9pt;")
        self._detail = QTableWidget()
        self._detail.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._detail.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)

        bottom = QWidget()
        bottom_lay = QVBoxLayout(bottom)
        bottom_lay.setContentsMargins(0, 0, 0, 0)
        bottom_lay.addWidget(self._detail_lbl)
        bottom_lay.addWidget(self._detail)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._grid)
        splitter.addWidget(bottom)
        splitter.setSizes([480, 180])
        root.addWidget(splitter, 1)

        self.setCentralWidget(central)

    # =====================================================================
    def _current_table(self) -> tuple[str, list[str]]:
        return _TABLES[self._table_combo.currentText()]

    def _load_table(self):
        table, cols = self._current_table()
        query_text = self._search.text().strip()
        self._detail_lbl.setVisible(table == "blueprints")
        self._detail.setVisible(table == "blueprints")
        self._detail.setRowCount(0)

        try:
            con = sqlite3.connect(str(DB_PATH))
            con.row_factory = sqlite3.Row
            sql = f"SELECT {','.join(cols)} FROM {table}"
            params: list = []
            if query_text:
                sql += " WHERE name LIKE ?"
                params.append(f"%{query_text}%")
            sql += " ORDER BY scanned_at DESC"
            rows = con.execute(sql, params).fetchall()
            con.close()
        except sqlite3.Error as e:
            self._count_lbl.setText(f"Erreur : {e}")
            self._grid.setRowCount(0)
            return

        self._grid.setSortingEnabled(False)
        self._grid.setColumnCount(len(cols))
        self._grid.setHorizontalHeaderLabels(cols)
        self._grid.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, col in enumerate(cols):
                self._grid.setItem(r, c, _make_item(col, row[col]))
        self._grid.resizeColumnsToContents()
        self._grid.setSortingEnabled(True)
        self._count_lbl.setText(f"{len(rows)} ligne(s)" + (f" — filtre : {query_text!r}" if query_text else ""))

    def _on_selection_changed(self):
        table, cols = self._current_table()
        if table != "blueprints":
            return
        selected = self._grid.selectedItems()
        if not selected:
            self._detail.setRowCount(0)
            return
        row_idx = selected[0].row()
        bp_id = self._grid.item(row_idx, cols.index("id")).text()

        con = sqlite3.connect(str(DB_PATH))
        con.row_factory = sqlite3.Row
        ingredients = con.execute(
            "SELECT slot, ingredient, quantity, unit, available"
            " FROM blueprint_ingredients WHERE blueprint_id=?", (bp_id,)).fetchall()
        stats = con.execute(
            "SELECT attribute, base_value, enhanced_value, delta"
            " FROM blueprint_stats WHERE blueprint_id=?", (bp_id,)).fetchall()
        con.close()

        detail_cols = ["type", "slot/attribut", "ingredient/base", "quantite/enhanced", "unite/delta", "disponible"]
        self._detail.setColumnCount(len(detail_cols))
        self._detail.setHorizontalHeaderLabels(detail_cols)
        self._detail.setRowCount(len(ingredients) + len(stats))
        r = 0
        for ing in ingredients:
            vals = ["ingredient", ing["slot"] or "", ing["ingredient"], ing["quantity"], ing["unit"] or "", ing["available"] or ""]
            for c, v in enumerate(vals):
                self._detail.setItem(r, c, _make_item(detail_cols[c], v))
            r += 1
        for st in stats:
            vals = ["stat", st["attribute"], st["base_value"], st["enhanced_value"], st["delta"] or "", ""]
            for c, v in enumerate(vals):
                self._detail.setItem(r, c, _make_item(detail_cols[c], v))
            r += 1
        self._detail.resizeColumnsToContents()


def main():
    if not DB_PATH.exists():
        print(f"Base introuvable : {DB_PATH}")
        print("Elle est creee automatiquement au premier screenshot scanne par ARIA.")
        sys.exit(1)
    app = QApplication(sys.argv)
    win = DbViewer()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
