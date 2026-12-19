"""
Éditeur du profil pilote (profile.json).
Sections : vaisseau principal, base, flotte, objectifs, préférences, notes.
"""
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QListWidget, QListWidgetItem, QGroupBox,
    QFrame, QInputDialog, QScrollArea, QWidget
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from core import profile as _profile


_STYLE = """
QDialog { background: #0a1420; color: #e0e0e0; }
QScrollArea { background: transparent; border: none; }
QGroupBox {
    border: 1px solid #00c8ff44; border-radius: 6px; margin-top: 10px;
    color: #00c8ff; font-weight: bold; padding: 10px 8px 8px 8px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }
QLabel { color: #c0c8d0; }
QLineEdit {
    background: #0d1f33; border: 1px solid #00c8ff44; border-radius: 4px;
    color: #e0e0e0; padding: 5px 8px; min-height: 24px;
}
QListWidget {
    background: #0d1f33; border: 1px solid #00c8ff33; border-radius: 4px;
    color: #e0e0e0; padding: 2px;
}
QListWidget::item { padding: 4px 6px; }
QListWidget::item:selected { background: #005070; color: #e0f0ff; }
QPushButton {
    background: #0d2a40; border: 1px solid #00c8ff66; border-radius: 4px;
    color: #00c8ff; padding: 5px 12px; min-height: 26px;
}
QPushButton:hover { background: #0d3a55; }
QPushButton#save {
    background: #003d55; border-color: #00c8ff; color: #00e5ff; font-weight: bold;
}
QPushButton#danger {
    border-color: #ff6644; color: #ff8866;
}
QPushButton#danger:hover { background: #3a1008; }
"""


class ProfileDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._data = _profile.load()
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle("ARIA Share — Profil pilote")
        self.setMinimumSize(520, 640)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(_STYLE)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(8)

        # Scrollable area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(
            "QScrollBar:vertical { background: #0a1420; width: 6px; border-radius: 3px; }"
            "QScrollBar::handle:vertical { background: #00c8ff44; border-radius: 3px; }"
        )
        content = QWidget()
        content.setStyleSheet("background: transparent;")
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        layout = QVBoxLayout(content)
        layout.setSpacing(10)
        layout.setContentsMargins(4, 4, 4, 4)

        # --- Vaisseau & base ---
        identity_group = QGroupBox("Identité du pilote")
        id_layout = QVBoxLayout(identity_group)

        row_ship = QHBoxLayout()
        row_ship.addWidget(QLabel("Vaisseau principal :"))
        self._ship_edit = QLineEdit(self._data.get("main_ship", ""))
        self._ship_edit.setPlaceholderText("ex: Constellation Taurus")
        row_ship.addWidget(self._ship_edit, 1)
        id_layout.addLayout(row_ship)

        row_base = QHBoxLayout()
        row_base.addWidget(QLabel("Base d'attache :     "))
        self._base_edit = QLineEdit(self._data.get("home_base", ""))
        self._base_edit.setPlaceholderText("ex: Lorville")
        row_base.addWidget(self._base_edit, 1)
        id_layout.addLayout(row_base)

        layout.addWidget(identity_group)

        # --- Flotte ---
        self._ships_list, ships_group = self._make_list_group(
            "Flotte (vaisseaux possédés)",
            self._data.get("ships_owned", []),
            "Ajouter un vaisseau",
            "Entrer le nom du vaisseau :",
        )
        layout.addWidget(ships_group)

        # --- Objectifs ---
        self._goals_list, goals_group = self._make_list_group(
            "Objectifs",
            self._data.get("goals", []),
            "Ajouter un objectif",
            "Entrer l'objectif :",
        )
        layout.addWidget(goals_group)

        # --- Préférences IA ---
        pref_group = QGroupBox("Préférences IA (injectées dans chaque prompt)")
        pref_outer = QVBoxLayout(pref_group)
        hint = QLabel("Ces lignes conditionnent toutes les réponses d'ARIA.")
        hint.setStyleSheet("color: #ffaa44; font-style: italic; border: none; background: transparent; padding: 0;")
        pref_outer.addWidget(hint)
        self._prefs_list, _ = self._make_list_group(
            None,
            self._data.get("preferences", []),
            "Ajouter une préférence",
            "Entrer la préférence (ex: répondre en français) :",
            parent_layout=pref_outer,
        )
        layout.addWidget(pref_group)

        # --- Notes libres ---
        self._notes_list, notes_group = self._make_list_group(
            "Notes libres",
            self._data.get("notes", []),
            "Ajouter une note",
            "Entrer la note :",
            min_height=120,
        )
        layout.addWidget(notes_group)

        layout.addStretch()

        # --- Buttons ---
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #00c8ff22;")
        outer.addWidget(sep)

        btn_row = QHBoxLayout()
        cancel_btn = QPushButton("Annuler")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QPushButton("Enregistrer")
        save_btn.setObjectName("save")
        save_btn.clicked.connect(self._save)
        btn_row.addStretch()
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        outer.addLayout(btn_row)

    def _make_list_group(
        self, title, items, add_label, add_prompt,
        min_height=80, parent_layout=None
    ):
        """
        Crée un QGroupBox (ou ajoute dans parent_layout) avec un QListWidget éditable.
        Retourne (list_widget, group_widget_or_None).
        """
        lst = QListWidget()
        lst.setMinimumHeight(min_height)
        for item in items:
            lst.addItem(QListWidgetItem(item))

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        add_btn = QPushButton("＋ Ajouter")
        add_btn.setFixedWidth(100)
        edit_btn = QPushButton("✎ Modifier")
        edit_btn.setFixedWidth(100)
        del_btn = QPushButton("✕ Supprimer")
        del_btn.setObjectName("danger")
        del_btn.setFixedWidth(110)

        btn_row.addWidget(add_btn)
        btn_row.addWidget(edit_btn)
        btn_row.addWidget(del_btn)
        btn_row.addStretch()

        def _add():
            text, ok = QInputDialog.getText(self, add_label, add_prompt)
            if ok and text.strip():
                lst.addItem(QListWidgetItem(text.strip()))

        def _edit():
            item = lst.currentItem()
            if not item:
                return
            text, ok = QInputDialog.getText(self, "Modifier", "Nouvelle valeur :", text=item.text())
            if ok and text.strip():
                item.setText(text.strip())

        def _delete():
            row = lst.currentRow()
            if row >= 0:
                lst.takeItem(row)

        add_btn.clicked.connect(_add)
        edit_btn.clicked.connect(_edit)
        del_btn.clicked.connect(_delete)

        if parent_layout is not None:
            parent_layout.addWidget(lst)
            parent_layout.addLayout(btn_row)
            return lst, None

        group = QGroupBox(title)
        group.setFont(QFont("Consolas", 9))
        grp_layout = QVBoxLayout(group)
        grp_layout.addWidget(lst)
        grp_layout.addLayout(btn_row)
        return lst, group

    def _collect_list(self, lst: QListWidget) -> list[str]:
        return [lst.item(i).text() for i in range(lst.count())]

    def _save(self):
        profile = _profile.load()
        profile["main_ship"]   = self._ship_edit.text().strip()
        profile["home_base"]   = self._base_edit.text().strip()
        profile["ships_owned"] = self._collect_list(self._ships_list)
        profile["goals"]       = self._collect_list(self._goals_list)
        profile["preferences"] = self._collect_list(self._prefs_list)
        profile["notes"]       = self._collect_list(self._notes_list)
        _profile.save(profile)
        self.accept()
