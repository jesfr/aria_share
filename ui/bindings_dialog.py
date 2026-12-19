from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QFileDialog, QTableWidget, QTableWidgetItem,
    QHeaderView, QFrame, QComboBox
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from core.sc_bindings import (
    import_xml, load_bindings, save_bindings, load_keywords, save_keywords,
    load_all_actions, _sc_key_to_pyautogui
)

_STYLE = """
    QDialog { background: #0a1420; color: #e0e0e0; }
    QTableWidget { background: #0a1e30; color: #c8dce8; border: 1px solid #00c8ff33;
                   gridline-color: #00c8ff22; font-family: Consolas; font-size: 8pt; }
    QTableWidget::item:selected { background: #0d3a55; }
    QHeaderView::section { background: #0d2a40; color: #00c8ff; border: none;
                           padding: 4px; font-family: Consolas; font-size: 8pt; }
    QLineEdit { background: #0d1f33; border: 1px solid #00c8ff44; border-radius: 4px;
                color: #e0e0e0; padding: 4px 8px; font-family: Consolas; }
    QPushButton { background: #0d2a40; border: 1px solid #00c8ff66; border-radius: 4px;
                  color: #00c8ff; padding: 6px 14px; }
    QPushButton:hover { background: #0d3a55; }
    QPushButton#save { background: #003d55; border-color: #00c8ff; color: #00e5ff; font-weight: bold; }
    QComboBox { background: #0d1f33; border: 1px solid #00c8ff44; border-radius: 4px;
                color: #e0e0e0; padding: 4px 8px; }
    QLabel { color: #c0c8d0; }
"""

# Noms lisibles pour les catégories SC
_CATEGORY_LABELS = {
    "seat_general": "Général siège",
    "spaceship_general": "Vaisseau général",
    "spaceship_movement": "Mouvement",
    "spaceship_quantum": "Quantum drive",
    "spaceship_targeting": "Ciblage",
    "spaceship_targeting_advanced": "Ciblage avancé",
    "spaceship_weapons": "Armes",
    "spaceship_missiles": "Missiles",
    "spaceship_defensive": "Défense/Boucliers",
    "spaceship_power": "Énergie",
    "spaceship_radar": "Radar",
    "spaceship_scanning": "Scanner",
    "spaceship_mining": "Minage",
    "spaceship_docking": "Amarrage",
    "vehicle_mfd": "MFD",
    "spaceship_view": "Vue",
    "vehicle_general": "Véhicule général",
    "vehicle_driver": "Pilotage véhicule",
    "player": "FPS joueur",
}

_ACTION_LABELS = {
    "v_afterburner": "Postcombustion",
    "v_shield_raise_level_forward": "Bouclier avant",
    "v_shield_raise_level_back": "Bouclier arrière",
    "v_shield_raise_level_left": "Bouclier gauche",
    "v_shield_raise_level_right": "Bouclier droit",
    "v_shield_raise_level_up": "Bouclier dessus",
    "v_shield_raise_level_down": "Bouclier dessous",
    "v_shield_reset_level": "Bouclier reset",
    "v_toggle_qdrive_engagement": "Quantum drive",
    "v_autoland": "Atterrissage auto",
    "v_deploy_landing_system": "Trains atterrissage",
    "v_retract_landing_system": "Rentrer trains",
    "v_flightready": "Flight ready",
    "v_eject": "Éjection",
    "v_self_destruct": "Auto-destruction",
    "v_toggle_all_doors": "Portes",
    "v_invoke_ping": "Ping radar",
    "v_set_flight_mode": "Mode vol",
    "v_set_guns_mode": "Mode canons",
    "v_set_missile_mode": "Mode missiles",
    "v_set_quantum_mode": "Mode quantum",
    "v_set_scan_mode": "Mode scan",
    "v_master_mode_cycle": "Cycle mode principal",
    "v_atc_request": "Demande ATC",
    "v_atc_loading_area_request": "Demande zone chargement",
    "v_toggle_jump_request": "Saut quantique",
    "v_ifcs_speed_limiter_toggle": "Limiteur vitesse",
    "v_ifcs_vector_decoupling_toggle": "Découplage vecteur",
    "v_engineering_assignment_shields_increase": "Énergie bouclier +",
    "v_engineering_assignment_shields_decrease": "Énergie bouclier -",
    "v_weapon_countermeasure_decoy_launch": "Lancer leurre",
    "v_weapon_countermeasure_noise_launch": "Lancer bruit",
    "v_weapon_countermeasure_decoy_launch_panic": "Leurres panique",
    "v_target_cycle_hostile_fwd": "Cible hostile suivante",
    "v_target_cycle_hostile_back": "Cible hostile précédente",
    "v_target_under_reticle": "Cibler sous réticule",
    "v_invoke_docking": "Amarrage",
    "v_mfd_quick_action_repair_all": "Réparer tout",
}


class _DirectCmdDialog(QDialog):
    """Dialogue d'ajout/modification d'une commande directe (touche non liée à une action SC)."""

    def __init__(self, parent=None, kw: str = "", key: str = "", duration: float = 0.0):
        super().__init__(parent)
        self.setWindowTitle("Commande directe")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(_STYLE)
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(14, 14, 14, 14)

        layout.addWidget(QLabel("Mot-clé vocal (ce que vous dites) :"))
        self._kw = QLineEdit(kw)
        self._kw.setPlaceholderText("ex: auto-destruction")
        layout.addWidget(self._kw)

        layout.addWidget(QLabel("Touche à appuyer :"))
        self._key = QLineEdit(key)
        self._key.setPlaceholderText("ex: backspace, f5, lalt+r, delete")
        layout.addWidget(self._key)

        layout.addWidget(QLabel("Maintenir appuyée (secondes, 0 = appui simple) :"))
        self._dur = QLineEdit(str(duration) if duration else "0")
        self._dur.setPlaceholderText("ex: 3.0")
        layout.addWidget(self._dur)

        note = QLabel("Astuce — auto-destruction SC : touche = backspace, maintenir = 3.0")
        note.setStyleSheet("color: #445566; font-size: 8pt; border: none; background: transparent; padding: 0;")
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        cancel = QPushButton("Annuler")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("OK")
        ok.setObjectName("save")
        ok.clicked.connect(self._validate)
        btn_row.addStretch()
        btn_row.addWidget(cancel)
        btn_row.addWidget(ok)
        layout.addLayout(btn_row)

    def _validate(self):
        if not self._kw.text().strip() or not self._key.text().strip():
            return
        self.accept()

    def values(self) -> tuple[str, str, float]:
        kw = self._kw.text().strip().lower()
        key = self._key.text().strip().lower()
        try:
            duration = float(self._dur.text().strip())
        except ValueError:
            duration = 0.0
        return kw, key, duration


class BindingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ARIA Share — Commandes vocales SC")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(750, 700)
        self._keywords = load_keywords()
        # Priorité : base complète SC (962 actions), fallback : bindings exportés
        all_actions = load_all_actions()
        exported = load_bindings()
        if all_actions:
            # Fusionner: les bindings exportés (touches perso) écrasent les defaults
            self._bindings = {}
            for name, data in all_actions.items():
                kb_bindings = [b for b in data.get("bindings", []) if b["device"] == "keyboard"]
                self._bindings[name] = {
                    "keys": [b["input"] for b in kb_bindings],
                    "input_raw": kb_bindings[0]["raw"] if kb_bindings else "",
                    "category": data.get("category", ""),
                    "label": data.get("label", ""),
                }
            # Écraser avec les bindings perso exportés si disponibles
            for name, data in exported.items():
                if name in self._bindings:
                    self._bindings[name]["keys"] = data.get("keys", [])
                    self._bindings[name]["input_raw"] = data.get("input_raw", "")
        else:
            self._bindings = exported
        self._init_ui()
        self._populate()
        self._populate_custom()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(16, 16, 16, 16)

        # Import XML
        import_row = QHBoxLayout()
        self._xml_path = QLineEdit()
        self._xml_path.setPlaceholderText("Chemin du fichier XML de bindings SC...")
        browse = QPushButton("Parcourir…")
        browse.clicked.connect(self._browse_xml)
        imp = QPushButton("Importer")
        imp.clicked.connect(self._import)
        import_row.addWidget(QLabel("Fichier SC :"))
        import_row.addWidget(self._xml_path, 1)
        import_row.addWidget(browse)
        import_row.addWidget(imp)
        layout.addLayout(import_row)

        self._import_status = QLabel(f"{len(self._bindings)} actions importées" if self._bindings else "Aucun fichier importé")
        self._import_status.setStyleSheet("color: #00c8ff88; font-size: 8pt; border: none; background: transparent; padding: 0;")
        layout.addWidget(self._import_status)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #00c8ff22;"); layout.addWidget(sep)

        # Filtre
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Filtrer :"))
        self._filter = QLineEdit()
        self._filter.setPlaceholderText("nom d'action ou mot-clé...")
        self._filter.textChanged.connect(self._populate)
        self._cat_filter = QComboBox()
        self._cat_filter.addItem("Toutes catégories", "")
        for k, v in _CATEGORY_LABELS.items():
            self._cat_filter.addItem(v, k)
        self._cat_filter.currentIndexChanged.connect(self._populate)
        filter_row.addWidget(self._filter, 1)
        filter_row.addWidget(self._cat_filter)
        layout.addLayout(filter_row)

        # Table
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Action SC", "Catégorie", "Touche", "Mot-clé vocal"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.SelectedClicked)
        self._table.verticalHeader().setVisible(False)
        layout.addWidget(self._table, 1)

        hint = QLabel("Double-clic sur 'Touche' (ex: n, lalt+r) ou 'Mot-clé vocal' pour éditer")
        hint.setStyleSheet("color: #445566; font-size: 8pt; border: none; background: transparent; padding: 0;")
        layout.addWidget(hint)

        # ── Commandes directes ───────────────────────────────────────────────
        sep_direct = QFrame()
        sep_direct.setFrameShape(QFrame.Shape.HLine)
        sep_direct.setStyleSheet("color: #00c8ff22;")
        layout.addWidget(sep_direct)

        direct_lbl = QLabel("Commandes directes (touches non liées à une action SC)")
        direct_lbl.setStyleSheet(
            "color: #00c8ff; font-weight: bold; border: none; background: transparent; padding: 2px 0;"
        )
        layout.addWidget(direct_lbl)

        direct_hint = QLabel(
            "Ex : mot-clé 'auto-destruction' → touche 'backspace' maintenue 3 secondes"
        )
        direct_hint.setStyleSheet(
            "color: #445566; font-size: 8pt; border: none; background: transparent; padding: 0;"
        )
        layout.addWidget(direct_hint)

        self._custom_table = QTableWidget(0, 3)
        self._custom_table.setHorizontalHeaderLabels(["Mot-clé vocal", "Touche", "Maintenir (s)"])
        self._custom_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._custom_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._custom_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._custom_table.setMaximumHeight(150)
        self._custom_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._custom_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._custom_table.verticalHeader().setVisible(False)
        layout.addWidget(self._custom_table)

        custom_btn_row = QHBoxLayout()
        add_btn = QPushButton("+ Ajouter")
        add_btn.clicked.connect(self._add_custom)
        edit_btn = QPushButton("Modifier")
        edit_btn.clicked.connect(self._edit_custom)
        del_btn = QPushButton("Supprimer")
        del_btn.clicked.connect(self._delete_custom)
        custom_btn_row.addWidget(add_btn)
        custom_btn_row.addWidget(edit_btn)
        custom_btn_row.addWidget(del_btn)
        custom_btn_row.addStretch()
        layout.addLayout(custom_btn_row)

        # ── Boutons principaux ───────────────────────────────────────────────
        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("color: #00c8ff22;"); layout.addWidget(sep2)

        btn_row = QHBoxLayout()
        cancel = QPushButton("Annuler"); cancel.clicked.connect(self.reject)
        save = QPushButton("Enregistrer"); save.setObjectName("save"); save.clicked.connect(self._save)
        btn_row.addStretch()
        btn_row.addWidget(cancel)
        btn_row.addWidget(save)
        layout.addLayout(btn_row)

    def _browse_xml(self):
        path, _ = QFileDialog.getOpenFileName(self, "Fichier bindings SC", "", "XML (*.xml)")
        if path:
            self._xml_path.setText(path)

    def _import(self):
        path = self._xml_path.text().strip()
        if not path:
            return
        try:
            n = import_xml(path)
            self._bindings = load_bindings()
            self._import_status.setText(f"{n} actions importées depuis le fichier")
            self._populate()
        except Exception as e:
            self._import_status.setText(f"Erreur : {e}")

    def _populate_custom(self):
        self._custom_table.setRowCount(0)
        for kw, value in self._keywords.items():
            if not isinstance(value, dict):
                continue
            row = self._custom_table.rowCount()
            self._custom_table.insertRow(row)
            key = value.get("key", "")
            duration = value.get("duration", 0)
            dur_str = str(duration) if duration else "0"

            item_kw = QTableWidgetItem(kw)
            item_key = QTableWidgetItem(key)
            item_key.setForeground(__import__('PyQt6.QtGui', fromlist=['QColor']).QColor(0, 200, 255))
            item_dur = QTableWidgetItem(dur_str)
            self._custom_table.setItem(row, 0, item_kw)
            self._custom_table.setItem(row, 1, item_key)
            self._custom_table.setItem(row, 2, item_dur)

    def _add_custom(self):
        dlg = _DirectCmdDialog(self)
        if dlg.exec():
            kw, key, duration = dlg.values()
            row = self._custom_table.rowCount()
            self._custom_table.insertRow(row)
            item_key = QTableWidgetItem(key)
            item_key.setForeground(__import__('PyQt6.QtGui', fromlist=['QColor']).QColor(0, 200, 255))
            self._custom_table.setItem(row, 0, QTableWidgetItem(kw))
            self._custom_table.setItem(row, 1, item_key)
            self._custom_table.setItem(row, 2, QTableWidgetItem(str(duration) if duration else "0"))

    def _edit_custom(self):
        row = self._custom_table.currentRow()
        if row < 0:
            return
        kw = self._custom_table.item(row, 0).text()
        key = self._custom_table.item(row, 1).text()
        try:
            duration = float(self._custom_table.item(row, 2).text())
        except (ValueError, AttributeError):
            duration = 0.0
        dlg = _DirectCmdDialog(self, kw, key, duration)
        if dlg.exec():
            kw, key, duration = dlg.values()
            item_key = QTableWidgetItem(key)
            item_key.setForeground(__import__('PyQt6.QtGui', fromlist=['QColor']).QColor(0, 200, 255))
            self._custom_table.setItem(row, 0, QTableWidgetItem(kw))
            self._custom_table.setItem(row, 1, item_key)
            self._custom_table.setItem(row, 2, QTableWidgetItem(str(duration) if duration else "0"))

    def _delete_custom(self):
        row = self._custom_table.currentRow()
        if row >= 0:
            self._custom_table.removeRow(row)

    def _populate(self):
        self._table.setRowCount(0)
        f = self._filter.text().lower()
        cat_filter = self._cat_filter.currentData()

        # Inverse: keyword → action (seulement les valeurs str, pas les dict)
        kw_by_action = {v: k for k, v in self._keywords.items() if isinstance(v, str)}

        for action, data in sorted(self._bindings.items(), key=lambda x: x[0]):
            cat = data.get("category", "")
            if cat_filter and cat != cat_filter:
                continue
            raw_label = data.get("label", "") or _ACTION_LABELS.get(action, "")
            label = raw_label if raw_label else action
            cat_label = _CATEGORY_LABELS.get(cat, cat) if cat else cat
            kw = kw_by_action.get(action, "")
            keys_str = " + ".join(data.get("keys", []))

            if f and f not in action.lower() and f not in label.lower() and f not in kw.lower():
                continue

            row = self._table.rowCount()
            self._table.insertRow(row)

            item_action = QTableWidgetItem(label)
            item_action.setData(Qt.ItemDataRole.UserRole, action)
            item_action.setFlags(item_action.flags() & ~Qt.ItemFlag.ItemIsEditable)

            item_cat = QTableWidgetItem(cat_label)
            item_cat.setFlags(item_cat.flags() & ~Qt.ItemFlag.ItemIsEditable)

            item_key = QTableWidgetItem(keys_str)
            item_key.setForeground(__import__('PyQt6.QtGui', fromlist=['QColor']).QColor(0, 200, 255))

            item_kw = QTableWidgetItem(kw)

            self._table.setItem(row, 0, item_action)
            self._table.setItem(row, 1, item_cat)
            self._table.setItem(row, 2, item_key)
            self._table.setItem(row, 3, item_kw)

    def _save(self):
        keywords = {}
        bindings_to_save = load_bindings()

        # Actions SC (table principale)
        for row in range(self._table.rowCount()):
            action = self._table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            key_item = self._table.item(row, 2)
            kw_item = self._table.item(row, 3)

            raw_key = key_item.text().strip().lower() if key_item else ""
            if raw_key:
                parsed_keys = _sc_key_to_pyautogui(raw_key)
                if not parsed_keys:
                    parsed_keys = [k.strip() for k in raw_key.replace("+", " ").split() if k.strip()]
                clean_raw = "+".join(parsed_keys)
                cat = self._bindings.get(action, {}).get("category", "")
                bindings_to_save[action] = {
                    "input_raw": f"kb1_{clean_raw}",
                    "keys": parsed_keys,
                    "category": cat
                }
            elif action in bindings_to_save and not raw_key:
                bindings_to_save.pop(action, None)

            kw = kw_item.text().strip().lower() if kw_item else ""
            if kw:
                keywords[kw] = action

        # Commandes directes (table secondaire)
        for row in range(self._custom_table.rowCount()):
            kw_item = self._custom_table.item(row, 0)
            key_item = self._custom_table.item(row, 1)
            dur_item = self._custom_table.item(row, 2)
            kw = kw_item.text().strip().lower() if kw_item else ""
            key = key_item.text().strip().lower() if key_item else ""
            if not kw or not key:
                continue
            try:
                duration = float(dur_item.text()) if dur_item else 0.0
            except ValueError:
                duration = 0.0
            keywords[kw] = {"type": "hold_key", "key": key, "duration": duration}

        save_bindings(bindings_to_save)
        save_keywords(keywords)
        self._keywords = keywords
        self.accept()
