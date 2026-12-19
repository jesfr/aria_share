"""
Panneau télémétrie : petite fenêtre en lecture seule, toujours au-dessus du jeu,
qui affiche les valeurs données par la télémétrie officielle (core/telemetry).
Déplaçable à la souris ; s'ouvre depuis Paramètres → Télémétrie.

Les valeurs affichées restent sur ce PC : rien n'est enregistré ni journalisé.
"""
from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

_WIDTH = 320

_MODE_LABELS = {"sol": "Sol", "nav": "NAV", "scm": "SCM", "furtif": "Furtif",
                "quantum": "Quantique", "vaisseau": "Vaisseau", "inconnu": "—"}

# Sélecteurs par nom d'objet : un style posé par un parent ne fuit pas sur les labels
_STYLE = """
QWidget { border: none; background: transparent; font-family: 'Segoe UI'; }
QWidget#panel { background: rgba(8, 18, 28, 210); border: 1px solid #1a3a5a; border-radius: 4px; }
QLabel#title { color: #8aadcc; font-size: 9px; font-weight: bold; }
QLabel#mode { color: #00e5ff; font-size: 10px; font-weight: bold; }
QLabel#status { color: #556677; font-size: 9px; padding: 1px 6px 3px 6px; }
QLabel#name { color: #6a9ab8; font-size: 10px; }
QLabel#value { color: #00e5ff; font-size: 10px; }
QWidget#sep { background: #1a3a5a; }
QPushButton { color: #556677; font-size: 10px; }
QPushButton:hover { color: #ff6666; }
"""


class _Row(QWidget):
    def __init__(self, name: str):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(8)
        self.name_label = QLabel(name)
        self.name_label.setObjectName("name")
        self.name_label.setFixedWidth(105)
        self.name_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.value_label = QLabel()
        self.value_label.setObjectName("value")
        self.value_label.setTextFormat(Qt.TextFormat.PlainText)   # textes venant du jeu
        self.value_label.setWordWrap(True)
        lay.addWidget(self.name_label)
        lay.addWidget(self.value_label, 1)


class TelemetryPanel(QWidget):
    visibility_changed = pyqtSignal(bool)   # affiché / masqué (bouton ✕ compris)

    def __init__(self, parent=None):
        super().__init__(parent,
                         Qt.WindowType.Window |
                         Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowTitle("ARIA Share — Télémétrie")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(_STYLE)
        self.setFixedWidth(_WIDTH)

        self._drag_pos: QPoint | None = None
        self._rows: dict[str, _Row] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        container = self._container = QWidget()
        container.setObjectName("panel")
        container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        root.addWidget(container)

        clay = QVBoxLayout(container)
        clay.setContentsMargins(4, 4, 4, 4)
        clay.setSpacing(0)

        head = QHBoxLayout()
        head.setContentsMargins(4, 2, 4, 2)
        head.setSpacing(8)
        title = QLabel("● Télémétrie")
        title.setObjectName("title")
        self._mode_label = QLabel(_MODE_LABELS["inconnu"])
        self._mode_label.setObjectName("mode")
        self.close_button = QPushButton("✕")
        self.close_button.setFixedSize(16, 16)
        self.close_button.clicked.connect(self.hide)
        head.addWidget(title, 1)
        head.addWidget(self._mode_label)
        head.addWidget(self.close_button)
        clay.addLayout(head)

        sep = QWidget()
        sep.setObjectName("sep")
        sep.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        sep.setFixedHeight(1)
        clay.addWidget(sep)

        self._rows_layout = QVBoxLayout()
        self._rows_layout.setContentsMargins(0, 2, 0, 2)
        self._rows_layout.setSpacing(1)
        clay.addLayout(self._rows_layout)

        self._status_label = QLabel("")
        self._status_label.setObjectName("status")
        self._status_label.setWordWrap(True)
        clay.addWidget(self._status_label)

        self._topmost_timer = QTimer(self)
        self._topmost_timer.timeout.connect(self._force_topmost)

    # -- API publique (thread Qt uniquement) -----------------------------------
    def update_values(self, zones: list[dict], flight_mode: str, status_message: str):
        """Affiche les zones reçues, dans leur ordre ; les absentes disparaissent."""
        self._mode_label.setText(_MODE_LABELS.get(flight_mode, _MODE_LABELS["inconnu"]))
        self._status_label.setText(status_message or "")

        values = {z["name"]: str(z["value"]) for z in zones or []}
        for name in [n for n in self._rows if n not in values]:
            row = self._rows.pop(name)
            self._rows_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        for index, (name, value) in enumerate(values.items()):
            row = self._rows.get(name)
            if row is None:
                row = self._rows[name] = _Row(name)
            if self._rows_layout.indexOf(row) != index:
                self._rows_layout.insertWidget(index, row)
                row.show()
            if row.value_label.text() != value:
                row.value_label.setText(value)
        self._fit_height()

    def _fit_height(self):
        """Ajuste la hauteur tout de suite : sans recalcul des deux mises en page,
        Qt garde la taille d'avant l'ajout ou le retrait des lignes."""
        inner = self._container.layout()
        inner.invalidate()
        inner.activate()
        self.layout().invalidate()
        self.layout().activate()
        height = (inner.totalHeightForWidth(_WIDTH) if inner.hasHeightForWidth()
                  else inner.totalSizeHint().height())
        self.setFixedHeight(height)

    # -- Fenêtre ----------------------------------------------------------------
    def showEvent(self, e):
        super().showEvent(e)
        self._force_topmost()
        self._topmost_timer.start(2000)
        self.visibility_changed.emit(True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self._topmost_timer.stop()
        self.visibility_changed.emit(False)

    def _force_topmost(self):
        try:
            import ctypes
            hwnd = int(self.winId())
            # HWND_TOPMOST ; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
            ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        except Exception:
            pass

    # -- Déplacement ------------------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() == Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e):
        self._drag_pos = None
