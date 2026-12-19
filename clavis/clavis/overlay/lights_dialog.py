"""Fenêtre de configuration du pont lumières Home Assistant (`clavis/lights.py`).

Associe un contrôle physique (détecté en appuyant dessus) à un effet lumineux,
avec test immédiat et sauvegarde dans `lights.json`. Design sombre cohérent
avec le reste de CLAVIS (`clavis/overlay/toast.py`) : carte `#161a1e`, accent
bleu `#5B8CFF`.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from clavis.lights import (
    ACTION_LABELS,
    ACTIONS,
    AVAILABLE_LIGHTS,
    HomeAssistantBridge,
    LightEffect,
    LightsConfig,
    control_key,
)

_BG = "#161a1e"
_CARD = "#1d222a"
_ACCENT = "#5B8CFF"
_TEXT = "#ffffff"
_MUTED = "#9aa3b2"
_BORDER = "#2a303b"

_STYLESHEET = f"""
QDialog {{ background: {_BG}; color: {_TEXT}; font-family: "Segoe UI"; }}
QLabel {{ color: {_TEXT}; background: transparent; }}
QLabel[muted="true"] {{ color: {_MUTED}; font-size: 11px; }}
QFrame#card {{ background: {_CARD}; border: 1px solid {_BORDER}; border-radius: 10px; }}
QPushButton {{
    background: #262c37; color: {_TEXT}; border: 1px solid {_BORDER};
    border-radius: 6px; padding: 6px 14px;
}}
QPushButton:hover {{ background: #2e3542; }}
QPushButton:disabled {{ color: {_MUTED}; }}
QPushButton#primary {{ background: {_ACCENT}; color: #0b1020; font-weight: 600; border: none; }}
QPushButton#primary:hover {{ background: #6f9bff; }}
QPushButton#danger {{ color: #ff8080; }}
QLineEdit, QComboBox, QSpinBox {{
    background: #11151b; color: {_TEXT}; border: 1px solid {_BORDER};
    border-radius: 6px; padding: 4px 8px;
}}
QListWidget {{
    background: #11151b; color: {_TEXT}; border: 1px solid {_BORDER};
    border-radius: 6px; outline: none;
}}
QListWidget::item {{ padding: 6px 8px; border-radius: 4px; }}
QListWidget::item:selected {{ background: {_ACCENT}; color: #0b1020; }}
QCheckBox {{ color: {_TEXT}; spacing: 8px; }}
QSlider::groove:horizontal {{ height: 4px; background: {_BORDER}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; background: {_ACCENT}; border-radius: 7px; }}
"""


def _card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    if title:
        heading = QLabel(title)
        heading.setFont(QFont("Segoe UI Semibold", 10))
        layout.addWidget(heading)
    return frame, layout


def _field_row(label_text: str, widget: QWidget) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    label = QLabel(label_text)
    label.setFixedWidth(110)
    label.setProperty("muted", "true")
    layout.addWidget(label)
    layout.addWidget(widget, 1)
    return row


def _color_swatch_style(color: tuple[int, int, int]) -> str:
    r, g, b = color
    return f"background-color: rgb({r},{g},{b}); border: 1px solid {_BORDER}; border-radius: 5px;"


class LightsDialog(QDialog):
    def __init__(self, config: LightsConfig, bridge: HomeAssistantBridge, event_bridge, active) -> None:
        super().__init__(None)
        self.setWindowTitle("Lumières — CLAVIS")
        self.setStyleSheet(_STYLESHEET)
        self.resize(760, 560)

        self._config = config
        self._bridge = bridge
        self._event_bridge = event_bridge
        self._active = active

        self._detecting = False
        self._current_key: str | None = None
        self._current_color: tuple[int, int, int] = (255, 255, 255)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)
        body.addWidget(self._build_bindings_card(), 1)
        body.addWidget(self._build_editor_card(), 2)

        root.addWidget(self._build_game_mode_card())

        self._refresh_bindings_list()
        self._set_editor_enabled(False)

    # -- en-tête : interrupteur + webhook --------------------------------------

    def _build_header(self) -> QWidget:
        frame, layout_v = _card()
        row = QHBoxLayout()
        layout_v.addLayout(row)

        title = QLabel("💡 Lumières de l'antre")
        title.setFont(QFont("Segoe UI Semibold", 13))
        row.addWidget(title)
        row.addStretch(1)

        self._enabled_check = QCheckBox("Synchronisées")
        self._enabled_check.setChecked(self._config.enabled)
        self._enabled_check.toggled.connect(self._on_enabled_toggled)
        row.addWidget(self._enabled_check)

        webhook_row = QHBoxLayout()
        webhook_label = QLabel("Webhook Home Assistant")
        webhook_label.setProperty("muted", "true")
        webhook_row.addWidget(webhook_label)
        self._webhook_edit = QLineEdit(self._config.webhook_url)
        self._webhook_edit.setPlaceholderText("http://192.168.1.50/api/webhook/...")
        self._webhook_edit.editingFinished.connect(self._save_webhook)
        webhook_row.addWidget(self._webhook_edit, 1)
        layout_v.addLayout(webhook_row)

        return frame

    def _on_enabled_toggled(self, checked: bool) -> None:
        self._config.enabled = checked
        self._config.save()
        if not checked:
            self._bridge.emergency_stop()

    def _save_webhook(self) -> None:
        self._config.webhook_url = self._webhook_edit.text().strip()
        self._config.save()

    # -- liste des boutons associés ---------------------------------------------

    def _build_bindings_card(self) -> QWidget:
        frame, layout = _card("Boutons associés")

        self._bindings_list = QListWidget()
        self._bindings_list.currentItemChanged.connect(self._on_binding_selected)
        layout.addWidget(self._bindings_list, 1)

        add_btn = QPushButton("+ Ajouter un bouton")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._on_add_clicked)
        layout.addWidget(add_btn)

        remove_btn = QPushButton("Supprimer la sélection")
        remove_btn.setObjectName("danger")
        remove_btn.clicked.connect(self._on_remove_clicked)
        layout.addWidget(remove_btn)

        return frame

    # -- éditeur d'effet ---------------------------------------------------------

    def _build_editor_card(self) -> QWidget:
        frame, layout = _card()

        self._detect_btn = QPushButton("Détecter un bouton")
        self._detect_btn.clicked.connect(self._on_detect_clicked)
        self._detected_label = QLabel("Aucun bouton sélectionné")
        self._detected_label.setFont(QFont("Segoe UI Semibold", 11))
        detect_row = QHBoxLayout()
        detect_row.addWidget(self._detect_btn)
        detect_row.addWidget(self._detected_label, 1)
        layout.addLayout(detect_row)

        self._action_combo = QComboBox()
        for action in ACTIONS:
            self._action_combo.addItem(ACTION_LABELS[action], action)
        self._action_combo.currentIndexChanged.connect(self._on_action_changed)
        layout.addWidget(_field_row("Effet", self._action_combo))

        color_widget = QWidget()
        color_layout = QHBoxLayout(color_widget)
        color_layout.setContentsMargins(0, 0, 0, 0)
        self._color_swatch = QLabel()
        self._color_swatch.setFixedSize(26, 22)
        self._color_swatch.setStyleSheet(_color_swatch_style(self._current_color))
        color_pick_btn = QPushButton("Choisir…")
        color_pick_btn.clicked.connect(self._on_pick_color)
        color_layout.addWidget(self._color_swatch)
        color_layout.addWidget(color_pick_btn)
        color_layout.addStretch(1)
        self._color_row = _field_row("Couleur", color_widget)
        layout.addWidget(self._color_row)

        lum_widget = QWidget()
        lum_layout = QHBoxLayout(lum_widget)
        lum_layout.setContentsMargins(0, 0, 0, 0)
        self._luminosite_slider = QSlider(Qt.Horizontal)
        self._luminosite_slider.setRange(1, 100)
        self._luminosite_slider.setValue(100)
        self._luminosite_value_lbl = QLabel("100 %")
        self._luminosite_value_lbl.setFixedWidth(42)
        self._luminosite_slider.valueChanged.connect(lambda v: self._luminosite_value_lbl.setText(f"{v} %"))
        lum_layout.addWidget(self._luminosite_slider, 1)
        lum_layout.addWidget(self._luminosite_value_lbl)
        self._lum_row = _field_row("Luminosité", lum_widget)
        layout.addWidget(self._lum_row)

        self._fois_spin = QSpinBox()
        self._fois_spin.setRange(1, 10)
        self._fois_spin.setValue(3)
        self._fois_row = _field_row("Nombre de fois", self._fois_spin)
        layout.addWidget(self._fois_row)

        self._vitesse_spin = QSpinBox()
        self._vitesse_spin.setRange(100, 2000)
        self._vitesse_spin.setSingleStep(10)
        self._vitesse_spin.setValue(300)
        self._vitesse_spin.setSuffix(" ms")
        self._vitesse_row = _field_row("Vitesse", self._vitesse_spin)
        layout.addWidget(self._vitesse_row)

        self._duree_spin = QSpinBox()
        self._duree_spin.setRange(1, 300)
        self._duree_spin.setValue(5)
        self._duree_spin.setSuffix(" s")
        self._duree_row = _field_row("Durée", self._duree_spin)
        layout.addWidget(self._duree_row)

        self._eteindre_fin_check = QCheckBox("Éteindre les lumières au relâchement")
        self._eteindre_fin_row = _field_row("À la fin", self._eteindre_fin_check)
        layout.addWidget(self._eteindre_fin_row)

        self._lights_label = QLabel("Lumières concernées (aucune cochée = toutes)")
        self._lights_label.setProperty("muted", "true")
        layout.addWidget(self._lights_label)
        self._lights_list = QListWidget()
        self._lights_list.setFixedHeight(130)
        for light_id, light_label in AVAILABLE_LIGHTS:
            item = QListWidgetItem(light_label)
            item.setData(Qt.UserRole, light_id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self._lights_list.addItem(item)
        layout.addWidget(self._lights_list)

        layout.addStretch(1)

        buttons_row = QHBoxLayout()
        test_btn = QPushButton("▶ Tester")
        test_btn.clicked.connect(self._on_test_clicked)
        save_btn = QPushButton("Enregistrer")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._on_save_binding_clicked)
        buttons_row.addWidget(test_btn)
        buttons_row.addStretch(1)
        buttons_row.addWidget(save_btn)
        layout.addLayout(buttons_row)

        self._editor_box = frame
        self._on_action_changed()
        return frame

    def _set_editor_enabled(self, enabled: bool) -> None:
        self._editor_box.setEnabled(enabled)

    def _on_action_changed(self) -> None:
        action = self._action_combo.currentData()
        self._fois_row.setVisible(action == "clignoter")
        self._vitesse_row.setVisible(action in ("clignoter", "clignoter_hold", "sequence"))
        self._duree_row.setVisible(action == "allumer_timer")
        self._eteindre_fin_row.setVisible(action == "clignoter_hold")
        self._color_row.setVisible(action != "eteindre")
        self._lum_row.setVisible(action in ("allumer", "couleur", "allumer_timer"))
        if action == "sequence":
            self._lights_label.setText(
                "Lumières du chenillard, dans l'ordre de la liste ci-dessous (au moins 2)"
            )
        else:
            self._lights_label.setText("Lumières concernées (aucune cochée = toutes)")

    def _on_pick_color(self) -> None:
        initial = QColor(*self._current_color)
        color = QColorDialog.getColor(initial, self, "Couleur de l'effet")
        if color.isValid():
            self._current_color = (color.red(), color.green(), color.blue())
            self._color_swatch.setStyleSheet(_color_swatch_style(self._current_color))

    def _effect_from_form(self) -> LightEffect:
        action = self._action_combo.currentData()
        checked_lights = [
            self._lights_list.item(i).data(Qt.UserRole)
            for i in range(self._lights_list.count())
            if self._lights_list.item(i).checkState() == Qt.Checked
        ]
        return LightEffect(
            action=action,
            couleur=list(self._current_color),
            luminosite=self._luminosite_slider.value(),
            fois=self._fois_spin.value() if action == "clignoter" else None,
            vitesse=self._vitesse_spin.value() if action in ("clignoter", "clignoter_hold", "sequence") else None,
            lumieres=checked_lights or None,
            duree=self._duree_spin.value() if action == "allumer_timer" else None,
            eteindre_fin=self._eteindre_fin_check.isChecked() if action == "clignoter_hold" else False,
        )

    def _load_effect_into_form(self, effect: LightEffect) -> None:
        index = self._action_combo.findData(effect.action)
        if index >= 0:
            self._action_combo.setCurrentIndex(index)
        self._current_color = tuple(effect.couleur) if effect.couleur else (255, 255, 255)
        self._color_swatch.setStyleSheet(_color_swatch_style(self._current_color))
        self._luminosite_slider.setValue(effect.luminosite or 100)
        self._fois_spin.setValue(effect.fois or 3)
        self._vitesse_spin.setValue(effect.vitesse or 300)
        self._duree_spin.setValue(effect.duree or 5)
        self._eteindre_fin_check.setChecked(effect.eteindre_fin)
        selected = set(effect.lumieres or [])
        for i in range(self._lights_list.count()):
            item = self._lights_list.item(i)
            item.setCheckState(Qt.Checked if item.data(Qt.UserRole) in selected else Qt.Unchecked)
        self._on_action_changed()

    # -- détection de bouton -------------------------------------------------

    def _on_detect_clicked(self) -> None:
        if self._detecting:
            return
        self._detecting = True
        self._detect_btn.setText("En attente d'un appui…")
        self._detect_btn.setEnabled(False)
        self._event_bridge.control_detected.connect(self._on_control_detected)

    def _on_control_detected(self, control_event) -> None:
        self._event_bridge.control_detected.disconnect(self._on_control_detected)
        self._detecting = False
        self._detect_btn.setText("Détecter un bouton")
        self._detect_btn.setEnabled(True)

        self._current_key = control_key(
            control_event.device_key, control_event.kind, control_event.index, control_event.direction
        )
        device_label = self._active.device_labels.get(control_event.device_key, control_event.device_key)
        self._detected_label.setText(f"{device_label} — {control_event.code}")

        existing = self._config.bindings.get(self._current_key)
        if existing is not None:
            self._load_effect_into_form(existing)
        self._set_editor_enabled(True)

    # -- liste des associations ----------------------------------------------

    def _refresh_bindings_list(self) -> None:
        self._bindings_list.clear()
        for key, effect in self._config.bindings.items():
            device_key, kind, index, direction = (key.split(":", 3) + ["", "", "", ""])[:4]
            device_label = self._active.device_labels.get(device_key, device_key)
            suffix = f"_{direction}" if direction else ""
            summary = f"{device_label} — {kind}{index}{suffix} → {ACTION_LABELS.get(effect.action, effect.action)}"
            item = QListWidgetItem(summary)
            item.setData(Qt.UserRole, key)
            self._bindings_list.addItem(item)

    def _on_binding_selected(self, current: QListWidgetItem, _previous: QListWidgetItem) -> None:
        if current is None:
            return
        key = current.data(Qt.UserRole)
        effect = self._config.bindings.get(key)
        if effect is None:
            return
        self._current_key = key
        device_key = key.split(":")[0] if key else key
        device_label = self._active.device_labels.get(device_key, device_key)
        self._detected_label.setText(f"{device_label} — {key}")
        self._load_effect_into_form(effect)
        self._set_editor_enabled(True)

    def _on_add_clicked(self) -> None:
        self._bindings_list.setCurrentItem(None)
        self._current_key = None
        self._detected_label.setText("Aucun bouton sélectionné")
        self._set_editor_enabled(False)
        self._on_detect_clicked()

    def _on_remove_clicked(self) -> None:
        item = self._bindings_list.currentItem()
        if item is None:
            return
        key = item.data(Qt.UserRole)
        self._config.set_binding(key, None)
        self._refresh_bindings_list()
        self._current_key = None
        self._detected_label.setText("Aucun bouton sélectionné")
        self._set_editor_enabled(False)

    def _on_test_clicked(self) -> None:
        self._bridge.test_effect(self._effect_from_form())

    def _on_save_binding_clicked(self) -> None:
        if not self._current_key:
            QMessageBox.warning(self, "Aucun bouton", "Détecte d'abord un bouton (ou sélectionne-en un dans la liste).")
            return
        self._config.set_binding(self._current_key, self._effect_from_form())
        self._refresh_bindings_list()

    # -- mode jeu --------------------------------------------------------------

    def _build_game_mode_card(self) -> QWidget:
        frame, layout_v = _card("Mode jeu")
        row = QHBoxLayout()
        layout_v.addLayout(row)

        self._game_auto_check = QCheckBox("Automatique (détecte Star Citizen)")
        self._game_auto_check.setChecked(self._config.game_mode_auto)
        self._game_auto_check.toggled.connect(self._on_game_auto_toggled)
        row.addWidget(self._game_auto_check)

        row.addSpacing(16)
        row.addWidget(QLabel("Ambiance :"))
        self._game_color_swatch = QLabel()
        self._game_color_swatch.setFixedSize(24, 20)
        self._game_color_swatch.setStyleSheet(_color_swatch_style(tuple(self._config.game_mode_couleur)))
        row.addWidget(self._game_color_swatch)
        game_color_btn = QPushButton("Couleur…")
        game_color_btn.clicked.connect(self._on_pick_game_color)
        row.addWidget(game_color_btn)

        self._game_lum_spin = QSpinBox()
        self._game_lum_spin.setRange(1, 100)
        self._game_lum_spin.setSuffix(" %")
        self._game_lum_spin.setValue(self._config.game_mode_luminosite)
        self._game_lum_spin.valueChanged.connect(self._on_game_luminosite_changed)
        row.addWidget(self._game_lum_spin)

        row.addStretch(1)

        start_btn = QPushButton("Activer maintenant")
        start_btn.clicked.connect(lambda: self._bridge.set_game_active(True))
        stop_btn = QPushButton("Désactiver maintenant")
        stop_btn.clicked.connect(lambda: self._bridge.set_game_active(False))
        row.addWidget(start_btn)
        row.addWidget(stop_btn)

        return frame

    def _on_game_auto_toggled(self, checked: bool) -> None:
        self._config.game_mode_auto = checked
        self._config.save()

    def _on_pick_game_color(self) -> None:
        initial = QColor(*self._config.game_mode_couleur)
        color = QColorDialog.getColor(initial, self, "Couleur d'ambiance mode jeu")
        if color.isValid():
            self._config.game_mode_couleur = [color.red(), color.green(), color.blue()]
            self._game_color_swatch.setStyleSheet(_color_swatch_style(tuple(self._config.game_mode_couleur)))
            self._config.save()

    def _on_game_luminosite_changed(self, value: int) -> None:
        self._config.game_mode_luminosite = value
        self._config.save()
