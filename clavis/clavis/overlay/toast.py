"""Mode toast (§7.1, mode d'affichage par défaut).

Bulle en coin bas-droite, fondu entrant/sortant, empilement max 3. Design carte
sombre translucide avec ombre portée et barre d'accent colorée par catégorie
(couleur dérivée du nom de catégorie, stable d'une session à l'autre).
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect, QWidget

from clavis.overlay.winapi import apply_overlay_window_styles

_CATEGORY_COLORS = [
    "#5B8CFF",  # bleu
    "#FF6B6B",  # corail
    "#4ECDC4",  # turquoise
    "#FFD166",  # ambre
    "#C77DFF",  # violet
    "#06D6A0",  # vert menthe
    "#F72585",  # magenta
    "#7BDFF2",  # cyan clair
]


_UNBOUND_COLOR = "#8B8F98"  # gris neutre : distingue "non assigné" d'une vraie catégorie
_OUTGAME_COLOR = "#FF4D4D"  # rouge : libellé hors-jeu assigné à la main (TeamSpeak, Discord, ARIA...)


def _color_for_category(category: str) -> QColor:
    index = (sum(ord(c) for c in category) if category else 0) % len(_CATEGORY_COLORS)
    return QColor(_CATEGORY_COLORS[index])


@dataclass
class ToastData:
    label: str
    category: str
    control_code: str
    device_label: str
    unbound: bool = False
    outgame: bool = False


LAYOUTS = ("A", "B", "C")
LAYOUT_LABELS = {
    "A": "A — Compact (horizontal)",
    "B": "B — Empilé (barre en haut)",
    "C": "C — Deux zones (bandeau bas)",
}
_LAYOUT_HEIGHT = {"A": 74, "B": 108, "C": 108}


class Toast(QWidget):
    WIDTH = 360
    RADIUS = 14

    def __init__(self, data: ToastData, ttl_ms: int, layout: str = "A") -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._layout = layout if layout in LAYOUTS else "A"
        self.resize(self.WIDTH, _LAYOUT_HEIGHT[self._layout])

        self._data = data
        if data.outgame:
            self._accent = QColor(_OUTGAME_COLOR)
        elif data.unbound:
            self._accent = QColor(_UNBOUND_COLOR)
        else:
            self._accent = _color_for_category(data.category)
        # le libellé lui-même passe en rouge pour un hors-jeu (§ "bien montrer que
        # c'est outgame") — pas seulement la barre d'accent.
        self._label_color = QColor(_OUTGAME_COLOR) if data.outgame else QColor(255, 255, 255, 240)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(32)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 170))
        self.setGraphicsEffect(shadow)

        self.setWindowOpacity(0.0)

        self._fade_in = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_in.setDuration(160)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(1.0)
        self._fade_in.setEasingCurve(QEasingCurve.OutCubic)

        self._fade_out = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_out.setDuration(260)
        self._fade_out.setStartValue(1.0)
        self._fade_out.setEndValue(0.0)
        self._fade_out.setEasingCurve(QEasingCurve.InCubic)
        self._fade_out.finished.connect(self.close)

        self._ttl_timer = QTimer(self)
        self._ttl_timer.setSingleShot(True)
        self._ttl_timer.timeout.connect(self._fade_out.start)
        self._ttl_timer.start(ttl_ms)

    def show_animated(self) -> None:
        self.show()
        self._fade_in.start()

    def paintEvent(self, event) -> None:  # noqa: ARG002 — signature imposée par Qt
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)
        card_path = QPainterPath()
        card_path.addRoundedRect(rect, self.RADIUS, self.RADIUS)
        painter.setClipPath(card_path)
        painter.fillPath(card_path, QColor(22, 24, 30, 238))

        subtitle = " · ".join(part for part in (self._data.category, self._data.device_label) if part)
        if self._layout == "A":
            self._paint_layout_a(painter, rect, subtitle)
        elif self._layout == "B":
            self._paint_layout_b(painter, rect, subtitle)
        else:
            self._paint_layout_c(painter, rect, subtitle)

    def _paint_layout_a(self, painter: QPainter, rect: QRect, subtitle: str) -> None:
        """Horizontal compact : barre d'accent à gauche, code aligné à droite."""
        accent_rect = QRect(rect.left(), rect.top() + 10, 4, rect.height() - 20)
        accent_path = QPainterPath()
        accent_path.addRoundedRect(accent_rect, 2, 2)
        painter.fillPath(accent_path, self._accent)

        painter.setPen(self._label_color)
        painter.setFont(QFont("Segoe UI Semibold", 11))
        painter.drawText(rect.adjusted(22, 12, -16, -36), Qt.AlignLeft | Qt.AlignTop, self._data.label)

        painter.setPen(QColor(255, 255, 255, 145))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(rect.adjusted(22, 38, -90, -10), Qt.AlignLeft | Qt.AlignTop, subtitle)

        painter.setPen(self._accent)
        painter.setFont(QFont("Consolas", 9, QFont.DemiBold))
        painter.drawText(rect.adjusted(0, 0, -16, 0), Qt.AlignRight | Qt.AlignVCenter, self._data.control_code)

    def _paint_layout_b(self, painter: QPainter, rect: QRect, subtitle: str) -> None:
        """Empilé : bandeau d'accent en haut, badge de code en bas à droite."""
        bar_rect = QRect(rect.left(), rect.top(), rect.width(), 6)
        painter.fillRect(bar_rect, self._accent)

        painter.setPen(self._label_color)
        painter.setFont(QFont("Segoe UI Semibold", 13))
        painter.drawText(rect.adjusted(20, 18, -20, -46), Qt.AlignLeft | Qt.AlignTop, self._data.label)

        painter.setPen(QColor(255, 255, 255, 145))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(rect.adjusted(20, 46, -100, -16), Qt.AlignLeft | Qt.AlignTop, subtitle)

        badge_font = QFont("Consolas", 10, QFont.DemiBold)
        painter.setFont(badge_font)
        metrics = painter.fontMetrics()
        badge_w = metrics.horizontalAdvance(self._data.control_code) + 24
        badge_rect = QRect(rect.right() - badge_w - 16, rect.bottom() - 32, badge_w, 22)
        badge_path = QPainterPath()
        badge_path.addRoundedRect(badge_rect, 11, 11)
        painter.fillPath(badge_path, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 46))
        painter.setPen(self._accent)
        painter.drawText(badge_rect, Qt.AlignCenter, self._data.control_code)

    def _paint_layout_c(self, painter: QPainter, rect: QRect, subtitle: str) -> None:
        """Deux zones : texte en haut, bandeau teinté avec le code en bas."""
        band_height = 34
        text_rect = QRect(rect.left(), rect.top(), rect.width(), rect.height() - band_height)

        painter.setPen(self._label_color)
        painter.setFont(QFont("Segoe UI Semibold", 12))
        painter.drawText(text_rect.adjusted(20, 14, -16, -18), Qt.AlignLeft | Qt.AlignTop, self._data.label)

        painter.setPen(QColor(255, 255, 255, 145))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(text_rect.adjusted(20, 40, -16, -6), Qt.AlignLeft | Qt.AlignTop, subtitle)

        band_rect = QRect(rect.left(), rect.bottom() - band_height, rect.width(), band_height)
        painter.fillRect(band_rect, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 40))

        painter.setPen(self._accent)
        painter.setFont(QFont("Consolas", 10, QFont.DemiBold))
        painter.drawText(band_rect.adjusted(0, 0, -16, 0), Qt.AlignRight | Qt.AlignVCenter, self._data.control_code)


ANCHORS = ("bottom-right", "bottom-left", "top-right", "top-left")
ANCHOR_LABELS = {
    "bottom-right": "Bas droite",
    "bottom-left": "Bas gauche",
    "top-right": "Haut droite",
    "top-left": "Haut gauche",
}


class ToastManager:
    """Empilement configurable (écran + coin), max 3 toasts simultanés (§7.1)."""

    MARGIN = 18
    SPACING = 10
    MAX_STACK = 3

    def __init__(
        self,
        ttl_ms: int = 2500,
        hide_from_capture: bool = False,
        screen=None,
        anchor: str = "bottom-right",
        layout: str = "A",
    ) -> None:
        self._ttl_ms = ttl_ms
        self._hide_from_capture = hide_from_capture
        self._toasts: list[Toast] = []
        self._screen = screen or QApplication.primaryScreen()
        self._anchor = anchor if anchor in ANCHORS else "bottom-right"
        self._layout = layout if layout in LAYOUTS else "A"

    @property
    def anchor(self) -> str:
        return self._anchor

    @property
    def layout(self) -> str:
        return self._layout

    @property
    def screen(self):
        return self._screen

    def set_layout(self, layout: str) -> None:
        if layout not in LAYOUTS:
            raise ValueError(f"layout inconnu : {layout!r} (attendu parmi {LAYOUTS})")
        self._layout = layout

    def set_screen(self, screen) -> None:
        """Change l'écran cible — utile pour un écran secondaire dédié au HOTAS
        (même besoin que le client web §7.2, solution plus simple en attendant P3)."""
        self._screen = screen
        self._reflow()

    def set_anchor(self, anchor: str) -> None:
        if anchor not in ANCHORS:
            raise ValueError(f"anchor inconnu : {anchor!r} (attendu parmi {ANCHORS})")
        self._anchor = anchor
        self._reflow()

    def show(self, data: ToastData) -> None:
        if len(self._toasts) >= self.MAX_STACK:
            self._toasts.pop(0).close()

        toast = Toast(data, ttl_ms=self._ttl_ms, layout=self._layout)
        toast.destroyed.connect(lambda: self._on_toast_destroyed(toast))
        self._toasts.append(toast)
        self._reflow()
        toast.show_animated()
        apply_overlay_window_styles(int(toast.winId()), hide_from_capture=self._hide_from_capture)

    def _on_toast_destroyed(self, toast: Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        self._reflow()

    def _reflow(self) -> None:
        screen_geo = (self._screen or QApplication.primaryScreen()).availableGeometry()
        from_bottom = self._anchor.startswith("bottom")
        from_right = self._anchor.endswith("right")

        cursor = screen_geo.bottom() - self.MARGIN if from_bottom else screen_geo.top() + self.MARGIN
        for toast in reversed(self._toasts):
            x = screen_geo.right() - self.MARGIN - toast.width() if from_right else screen_geo.left() + self.MARGIN
            if from_bottom:
                cursor -= toast.height()
                toast.move(x, cursor)
                cursor -= self.SPACING
            else:
                toast.move(x, cursor)
                cursor += toast.height() + self.SPACING
