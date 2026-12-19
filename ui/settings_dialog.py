"""
Dialog Parametres d'ARIA (session AQ) -- style "reglages modernes" :
navigation laterale a icones, pages defilantes faites de cartes, une ligne par
reglage (titre + description a gauche, commande a droite), interrupteurs,
touches affichees en "keycap" cliquables.

Regles de fonctionnement :
- Les REGLAGES ne s'appliquent qu'a "Enregistrer" ; Enregistrer reste grise
  tant que rien n'a change ou qu'un conflit bloque (meme touche pour la voix
  et la capture...). ui/overlay.py::_apply_settings ne relance que les
  services dont un reglage a change.
- Les ACTIONS (Configurer…, panneau telemetrie, tests voix/micro/telemetrie,
  durees d'autodestruction, remise a zero du cout) agissent immediatement.
- Aucun widget Qt n'est touche depuis un autre thread : captures de touche
  (pynput), bouton joystick (pygame), tests voix/micro/telemetrie passent par
  des pyqtSignal.
- La phrase de passe de la telemetrie ne se saisit qu'ici : elle n'est ni
  journalisee ni servie a l'ecran Xeneon (core/settings_api.py).

Piege : ui/overlay.py pose un style SANS selecteur ("border: 1px solid
#00c8ff; ...") qui s'applique a tous ses descendants, y compris ce dialog
(parent = overlay) -- d'ou la regle de remise a zero `QWidget { border: none;
background: transparent; }` en tete de _STYLE (le style propre d'un widget
l'emporte toujours sur celui herite du parent).
"""
import asyncio
import webbrowser
import os
import tempfile
import threading
from pathlib import Path

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap, QPolygonF
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QProgressBar, QPushButton, QScrollArea, QSlider, QSpinBox, QStackedWidget,
    QVBoxLayout, QWidget,
)

from core import api_keys, config, hotkey, llm, providers, self_destruct, settings_api, settings_model, telemetry
from core.hotkey import list_joysticks
from core.usage import (GROQ_MIN_BILLED_S, get_stats, groq_prices, prices as usage_prices,
                        reset as reset_usage)

_EUR_PER_USD = 0.92   # indicatif, pas de taux de change en direct

_SOURCE_LABELS = {
    "chat":          "Chat vocal",
    "screen_parser": "Captures d'écran (prix)",
    # Historique de la v1 (lecture d'ecran), encore present dans usage.json
    "hud_vision":    "Vision HUD (v1)",
    "multi_alert":   "Alerte tactique (v1)",
    "learning":      "Apprentissage HUD (v1)",
}

# Palette
BG, SIDEBAR, CARD, LINE = "#0b1320", "#080e18", "#101b2b", "#1a2a3e"
TEXT, MUTED, DIM = "#e6edf5", "#8a9bb0", "#5c6d82"
ACCENT, ACCENT_BG = "#22c7ff", "#0c2e44"
OK, BAD, WARN = "#3ddc97", "#ff6b6b", "#ffb547"

# (titre, glyphe Segoe Fluent Icons / MDL2 Assets)
PAGES = [
    ("Contrôles",          "\ue765"),   # KeyboardClassic
    ("IA et clés",         "\ue99a"),   # Robot
    ("Voix",               "\ue720"),   # Microphone
    ("Overlay",            "\ue7f4"),   # TVMonitor
    ("Télémétrie",         "\ue9d9"),   # Diagnostic
    ("Alertes",            "\uea8f"),   # Ringer
    ("Commandes & profil", "\ue77b"),   # Contact
    ("Jeu",                "\ue7fc"),   # Game
    ("Intégrations",       "\ue71b"),   # Link
    ("Coût API",           "\ue9d2"),   # AreaChart
    ("Avancé",             "\ue713"),   # Setting
    ("Notice",             "\ue946"),   # Info
]
_ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")


def _arrow_png() -> str:
    """Petite fleche de QComboBox (le QSS n'en dessine pas sans image)."""
    path = Path(tempfile.gettempdir()) / "aria_combo_arrow.png"
    if not path.exists():
        pm = QPixmap(12, 8)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(MUTED))
        p.drawPolygon(QPolygonF([QPointF(1, 1), QPointF(11, 1), QPointF(6, 7)]))
        p.end()
        pm.save(str(path))
    return path.as_posix()


def _style() -> str:
    return f"""
QWidget {{ border: none; background: transparent; border-radius: 0; color: {TEXT};
          font-family: 'Segoe UI'; font-size: 10pt; }}
QDialog {{ background: {BG}; }}
QWidget#sidebar {{ background: {SIDEBAR}; border-right: 1px solid {LINE}; }}
QLabel#brand {{ color: {TEXT}; font-size: 13pt; font-weight: 600; padding: 2px 4px; }}
QLabel#brandSub {{ color: {DIM}; font-size: 8.5pt; padding: 0 4px; }}
QListWidget#nav {{ outline: 0; }}
QListWidget#nav::item {{ color: {MUTED}; padding: 2px 8px; margin: 1px 0; border-radius: 8px; }}
QListWidget#nav::item:hover:!selected {{ background: #0f1a29; color: {TEXT}; }}
QListWidget#nav::item:selected {{ background: {ACCENT_BG}; color: {TEXT}; }}
QLabel#pageTitle {{ font-size: 18pt; font-weight: 600; }}
QLabel#pageSub {{ color: {MUTED}; }}
QLabel#section {{ color: {DIM}; font-size: 8.5pt; font-weight: 600; letter-spacing: 1px;
                  padding: 10px 2px 2px 2px; }}
QFrame#card {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 12px; }}
QFrame#sep {{ background: {LINE}; max-height: 1px; min-height: 1px; }}
QLabel#rowTitle {{ font-size: 10pt; }}
QLabel#rowDesc {{ color: {MUTED}; font-size: 8.5pt; }}
QLabel#note {{ color: {DIM}; font-size: 8.5pt; }}
QLabel#chipOk, QLabel#chipBad, QLabel#chipWarn {{ border-radius: 9px; padding: 2px 9px; font-size: 8.5pt; }}
QLabel#chipOk {{ color: {OK}; background: #0f2c24; }}
QLabel#chipBad {{ color: {BAD}; background: #2f1519; }}
QLabel#chipWarn {{ color: {WARN}; background: #2e2412; }}
QLabel#kpiValue {{ font-size: 17pt; font-weight: 600; }}
QLabel#kpiLabel {{ color: {MUTED}; font-size: 8.5pt; }}
QLabel#techName {{ color: {DIM}; font-family: 'Cascadia Mono', Consolas; font-size: 8pt; }}
QLabel#warnText {{ color: {WARN}; font-size: 8.5pt; }}
QLabel#msgBad {{ color: {BAD}; }}
QLabel#msgWarn {{ color: {WARN}; }}
QLabel#msgInfo {{ color: {MUTED}; }}
QWidget#footer {{ background: {SIDEBAR}; border-top: 1px solid {LINE}; }}
QLineEdit, QComboBox, QSpinBox {{
    background: #0a1422; border: 1px solid {LINE}; border-radius: 8px;
    padding: 6px 10px; min-height: 20px; selection-background-color: {ACCENT_BG};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:read-only {{ color: {MUTED}; }}
QComboBox QLineEdit {{ background: transparent; border: none; padding: 0; min-height: 0; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url({_arrow_png()}); width: 12px; height: 8px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {LINE};
    selection-background-color: {ACCENT_BG}; outline: 0; padding: 4px; }}
QPushButton {{ background: #15253a; border: 1px solid {LINE}; border-radius: 8px;
    color: {TEXT}; padding: 7px 16px; }}
QPushButton:hover {{ background: #1b304a; border-color: #2a4462; }}
QPushButton:pressed {{ background: #122236; }}
QPushButton:disabled {{ color: {DIM}; background: #0f1a29; border-color: {LINE}; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: #04121c; font-weight: 600; }}
QPushButton#primary:hover {{ background: #5ad6ff; }}
QPushButton#primary:disabled {{ background: #12324a; border-color: #12324a; color: #4d7390; }}
QPushButton#ghost {{ background: transparent; border-color: transparent; color: {MUTED}; }}
QPushButton#ghost:hover {{ color: {TEXT}; background: #0f1a29; }}
QPushButton#danger {{ background: transparent; border-color: #5a2a30; color: {BAD}; }}
QPushButton#danger:hover {{ background: #2f1519; }}
QLineEdit#mono {{ font-family: 'Cascadia Mono', Consolas; font-size: 9pt; }}
QPushButton#tocChip {{ background: #0f1a29; border: 1px solid {LINE}; border-radius: 13px;
    color: {MUTED}; padding: 4px 12px; font-size: 9pt; }}
QPushButton#tocChip:hover {{ color: {TEXT}; border-color: {ACCENT}; }}
QPushButton#keycap {{
    background: #16263b; border: 1px solid #2a4060; border-bottom: 3px solid #2a4060;
    border-radius: 7px; padding: 5px 14px; min-width: 90px;
    font-family: 'Cascadia Mono', Consolas; font-size: 10pt; font-weight: 600;
}}
QPushButton#keycap:hover {{ border-color: {ACCENT}; }}
QPushButton#keycap[capturing="true"] {{ color: {ACCENT}; border-color: {ACCENT}; background: {ACCENT_BG}; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 16px; height: 16px; margin: -6px 0;
    border-radius: 8px; }}
QProgressBar {{ background: #0a1422; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QScrollBar:vertical {{ width: 8px; background: transparent; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: #22344c; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
"""


# ── Petits composants ────────────────────────────────────────────────────────
class ToggleSwitch(QCheckBox):
    """Interrupteur a glissiere (API QCheckBox : isChecked/setChecked/toggled)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(46, 26)

    def sizeHint(self):
        return QSize(46, 26)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(1, 3, 44, 20)
        on = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT if on else "#26364c"))
        if not self.isEnabled():
            p.setOpacity(0.4)
        p.drawRoundedRect(r, 10, 10)
        p.setBrush(QColor("#04121c" if on else TEXT))
        x = r.right() - 18 if on else r.left() + 2
        p.drawEllipse(QRectF(x, r.top() + 2, 16, 16))
        p.end()


def _pretty_key(key: str) -> str:
    names = {"page_up": "Page ↑", "page_down": "Page ↓", "space": "Espace", "esc": "Échap",
             "enter": "Entrée", "backspace": "Retour", "delete": "Suppr", "insert": "Inser",
             "home": "Début", "end": "Fin", "tab": "Tab", "up": "↑", "down": "↓",
             "left": "←", "right": "→", "caps_lock": "Verr. Maj", "pause": "Pause",
             "scroll_lock": "Arrêt défil", "print_screen": "Impr. écran", "menu": "Menu"}
    if not key:
        return "—"
    if key in names:
        return names[key]
    if len(key) == 1:
        return key.upper()
    if key.startswith("f") and key[1:].isdigit():
        return key.upper()
    return key.replace("_r", " droit").replace("_l", " gauche").replace("_", " ").capitalize()


class KeyCap(QPushButton):
    """Touche affichee comme une touche de clavier ; cliquer = capturer."""

    def __init__(self, value: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("keycap")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Cliquer puis appuyer sur la touche à utiliser")
        self._value = ""
        self.setValue(value)

    def value(self) -> str:
        return self._value

    def setValue(self, value: str):
        self._value = value or ""
        self.setText(_pretty_key(self._value))

    def setCapturing(self, on: bool):
        self.setProperty("capturing", "true" if on else "false")
        self.setText("Appuie sur une touche…" if on else _pretty_key(self._value))
        self.style().unpolish(self)
        self.style().polish(self)


class _Spin(QSpinBox):
    """La molette ne change la valeur qu'apres un clic dans la case : faire
    defiler la page ne doit pas modifier un seuil au passage."""

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


# (titre de carte, note, [(cle de DEFAULT_THRESHOLDS, libelle, description)])
_ALERT_CARDS = [
    ("Boucliers", "Silencieuses en mode NAV et pendant un saut quantique.", [
        ("shields_warn", "Bouclier faible", "Annonce sous ce pourcentage, face par face."),
        ("shields_crit", "Bouclier critique", "Annonce urgente sous ce pourcentage.")]),
    ("Coque", "", [
        ("hull_warn", "Coque endommagée", "Annonce sous ce pourcentage."),
        ("hull_crit", "Coque critique", "Annonce urgente sous ce pourcentage.")]),
    ("Carburant hydrogène", "", [
        ("h2_warn", "Hydrogène faible", "Annonce sous ce pourcentage."),
        ("h2_crit", "Hydrogène critique", "Annonce urgente sous ce pourcentage.")]),
    ("Carburant quantique", "", [
        ("qt_warn", "Quantique faible", "Annonce sous ce pourcentage."),
        ("qt_crit", "Quantique critique", "Annonce urgente sous ce pourcentage.")]),
    ("Contre-mesures", "Une seconde annonce a lieu quand il n'y en a plus.", [
        ("decoy_warn", "Leurres bientôt épuisés", "Annonce quand il en reste ce nombre ou moins."),
        ("noise_warn", "Brouillage bientôt épuisé", "Annonce quand il en reste ce nombre ou moins.")]),
    ("Pilote", "", [
        ("health_warn", "Santé", "Annonce urgente sous ce pourcentage."),
        ("oxygen_warn", "Oxygène", "Annonce urgente sous ce pourcentage.")]),
]

_STATUS_CHIPS = {"connected": (True, "Connecté"), "connecting": (None, "Connexion"),
                 "waiting": (None, "En attente"), "disabled": (None, "Désactivée"),
                 "unreachable": (False, "Injoignable"), "refused": (False, "Refusée")}


def _label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if name:
        lbl.setObjectName(name)
    lbl.setWordWrap(wrap)
    return lbl


def _set_chip(lbl: QLabel, ok: bool | None, text: str):
    lbl.setObjectName({True: "chipOk", False: "chipBad", None: "chipWarn"}[ok])
    lbl.setText(("✓  " if ok else "✕  " if ok is False else "!  ") + text)
    lbl.style().unpolish(lbl)
    lbl.style().polish(lbl)


def _money(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def _int(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def _glyph_icon(glyph: str, color: str) -> QPixmap:
    pm = QPixmap(40, 40)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    f = QFont(_ICON_FONTS[0])
    f.setFamilies(list(_ICON_FONTS))
    f.setPixelSize(26)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, glyph)
    p.end()
    return pm


class _Card(QFrame):
    """Carte : suite de lignes separees par un filet."""

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(18, 6, 18, 6)
        self._lay.setSpacing(0)
        self._n = 0

    def add(self, widget: QWidget):
        if self._n:
            sep = QFrame()
            sep.setObjectName("sep")
            self._lay.addWidget(sep)
        self._lay.addWidget(widget)
        self._n += 1
        return widget

    def row(self, title: str, desc: str = "", *controls, stretch_control: bool = False):
        """Ligne de reglage : titre (+ description) a gauche, commandes a droite."""
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 12, 0, 12)
        h.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(2)
        t = _label(title, "rowTitle")
        left.addWidget(t)
        d = None
        if desc:
            d = _label(desc, "rowDesc", wrap=True)
            left.addWidget(d)
        h.addLayout(left, 1 if not stretch_control else 0)
        for c in controls:
            if isinstance(c, QWidget):
                h.addWidget(c, 1 if stretch_control and isinstance(c, (QLineEdit, QComboBox)) else 0,
                            Qt.AlignmentFlag.AlignVCenter)
        self.add(w)
        w.title_label, w.desc_label = t, d
        return w


# ── Popup : choix des outils StarHead ────────────────────────────────────────
class StarHeadToolsDialog(QDialog):
    """Liste des 17 outils StarHead, groupes par theme, un interrupteur chacun.
    Ne sauvegarde rien : Valider renvoie la selection au dialog Parametres, qui
    l'enregistre avec le reste (meme regle que tous les reglages)."""

    def __init__(self, selected, parent=None):
        super().__init__(parent)
        from core import starhead
        self._catalog = starhead.CATALOG
        self._defaults = set(starhead.DEFAULT_TOOLS)
        self.setWindowTitle("ARIA Share — Outils StarHead")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(_style())
        self.resize(760, 720)
        self.setMinimumSize(620, 480)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QWidget()
        hv = QVBoxLayout(head)
        hv.setContentsMargins(30, 22, 30, 10)
        hv.setSpacing(4)
        hv.addWidget(_label("Outils StarHead", "pageTitle"))
        hv.addWidget(_label("Choisis les outils que l'IA peut utiliser pour répondre à tes questions. "
                            "Les outils recommandés évitent les doublons : moins d'outils, c'est "
                            "un choix plus sûr pour l'IA.", "pageSub", wrap=True))
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 10, 0, 0)
        self._count = _label("", "rowTitle")
        bar.addWidget(self._count, 1)
        reco = QPushButton("Rétablir les recommandés")
        reco.setObjectName("ghost")
        reco.clicked.connect(self._reset_defaults)
        bar.addWidget(reco)
        hv.addLayout(bar)
        outer.addWidget(head)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(30, 0, 30, 20)
        lay.setSpacing(8)
        self.switches: dict[str, ToggleSwitch] = {}
        group, card = None, None
        for tool in self._catalog:
            if tool["group"] != group:
                group = tool["group"]
                lay.addWidget(_label(group.upper(), "section"))
                card = _Card()
                lay.addWidget(card)
            sw = ToggleSwitch()
            sw.setChecked(tool["name"] in selected)
            sw.toggled.connect(self._update_count)
            self.switches[tool["name"]] = sw
            chip = QLabel("")
            _set_chip(chip, True, "Recommandé")
            row = card.row(tool["title"], tool["desc"], chip, sw)
            left = row.layout().itemAt(0).layout()
            if tool.get("note"):
                left.addWidget(_label("⚠  " + tool["note"], "warnText", wrap=True))
            left.addWidget(_label(tool["name"], "techName"))
            chip.setVisible(bool(tool["default"]))
        lay.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        footer = QWidget()
        footer.setObjectName("footer")
        fh = QHBoxLayout(footer)
        fh.setContentsMargins(20, 12, 20, 12)
        fh.addWidget(_label("Le choix s'applique à l'enregistrement des Paramètres.", "msgInfo"), 1)
        cancel = QPushButton("Annuler")
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Valider")
        ok.setObjectName("primary")
        ok.setMinimumWidth(120)
        ok.clicked.connect(self.accept)
        fh.addWidget(cancel)
        fh.addWidget(ok)
        outer.addWidget(footer)
        self._update_count()

    def selected(self) -> tuple:
        return tuple(t["name"] for t in self._catalog if self.switches[t["name"]].isChecked())

    def _reset_defaults(self):
        for name, sw in self.switches.items():
            sw.setChecked(name in self._defaults)

    def _update_count(self, *_):
        self._count.setText(f"{len(self.selected())} sur {len(self._catalog)} outils activés")


# ── Dialog ───────────────────────────────────────────────────────────────────
class SettingsDialog(QDialog):
    # Relais thread -> Qt (jamais de setText hors du thread Qt)
    _key_captured    = pyqtSignal(str, str)   # (cible "hotkey"|"capture_hotkey", touche)
    _button_captured = pyqtSignal(int, int)   # (index joystick, bouton)
    _tts_done        = pyqtSignal(str)
    _mic_done        = pyqtSignal(str)
    _starhead_done   = pyqtSignal(str)
    _ai_test_done = pyqtSignal(str)
    _telemetry_done  = pyqtSignal(bool, str)

    PAGES = [t for t, _ in PAGES]

    def __init__(self, parent=None, on_save=None):
        super().__init__(parent)
        self._on_save = on_save
        self._cfg = config.load()
        self._capture_target: str | None = None
        self._fallback_listener = None
        self._key_captured.connect(self._on_key_captured)
        self._button_captured.connect(self._on_button_captured)
        self._tts_done.connect(self._on_tts_done)
        self._mic_done.connect(self._on_mic_done)
        self._starhead_done.connect(self._on_starhead_done)
        self._telemetry_done.connect(self._on_telemetry_done)
        self._ai_test_done.connect(self._on_ai_test_done)
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(1000)
        self._status_timer.timeout.connect(self._refresh_telemetry_status)
        self._capture_timeout = QTimer(self)
        self._capture_timeout.setSingleShot(True)
        self._capture_timeout.timeout.connect(self._cancel_capture)
        self._init_ui()
        self._initial = self._collect()
        self._refresh_state()

    # ── Structure ────────────────────────────────────────────────────────────
    def _init_ui(self):
        self.setWindowTitle("ARIA Share — Paramètres")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setStyleSheet(_style())
        self.resize(960, 660)
        self.setMinimumSize(780, 600)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)

        # Barre laterale
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(232)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 18, 14, 14)
        sv.setSpacing(2)
        sv.addWidget(_label("ARIA Share", "brand"))
        sv.addWidget(_label("Paramètres", "brandSub"))
        sv.addSpacing(14)
        self._nav = QListWidget()
        self._nav.setObjectName("nav")
        self._nav.setIconSize(QSize(20, 20))
        self._nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._nav.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        for title, glyph in PAGES:
            icon = QIcon()
            icon.addPixmap(_glyph_icon(glyph, MUTED), QIcon.Mode.Normal)
            icon.addPixmap(_glyph_icon(glyph, ACCENT), QIcon.Mode.Selected)
            item = QListWidgetItem(icon, "  " + title, self._nav)
            item.setSizeHint(QSize(0, 36))   # les 11 pages tiennent a la hauteur minimale
        sv.addWidget(self._nav, 1)
        body.addWidget(side)

        # Pages
        self._stack = QStackedWidget()
        self._page_scrolls: list[QScrollArea] = []
        builders = [self._page_controls, self._page_ai, self._page_voice, self._page_overlay,
                    self._page_telemetry, self._page_alerts, self._page_commands, self._page_game,
                    self._page_integrations, self._page_cost, self._page_advanced,
                    self._page_notice]
        subtitles = [
            "Touches et bouton joystick pour parler à ARIA et capturer l'écran.",
            "Quelle intelligence artificielle répond à tes questions, et ta clé.",
            "Moteur de synthèse vocale, test du micro et reconnaissance vocale.",
            "Apparence de la fenêtre de réponse au-dessus du jeu.",
            "Les valeurs exactes du vaisseau, données par le jeu lui-même.",
            "Quand ARIA doit te prévenir. 0 coupe une alerte.",
            "Commandes vocales Star Citizen, profil pilote et autodestruction.",
            "Emplacements des fichiers Star Citizen et moniteur de capture.",
            "Services en ligne et écrans compagnons.",
            "Estimation pour Claude (IA) et Groq (voix). Les autres services ne sont pas estimés.",
            "Dossier des données.",
            "À quoi sert chaque réglage, la télémétrie et les alertes.",
        ]
        for (title, _), sub, build in zip(PAGES, subtitles, builders):
            content = QWidget()
            lay = QVBoxLayout(content)
            lay.setContentsMargins(34, 26, 34, 24)
            lay.setSpacing(8)
            lay.addWidget(_label(title, "pageTitle"))
            lay.addWidget(_label(sub, "pageSub", wrap=True))
            lay.addSpacing(8)
            build(lay)
            lay.addStretch()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(content)
            self._stack.addWidget(scroll)
            self._page_scrolls.append(scroll)
        self._nav.currentRowChanged.connect(self._stack.setCurrentIndex)
        self._nav.setCurrentRow(0)
        body.addWidget(self._stack, 1)
        outer.addLayout(body, 1)

        # Pied
        footer = QWidget()
        footer.setObjectName("footer")
        fh = QHBoxLayout(footer)
        fh.setContentsMargins(20, 12, 20, 12)
        fh.setSpacing(8)
        self._problem_lbl = _label("", "msgInfo", wrap=True)
        fh.addWidget(self._problem_lbl, 1)
        close_btn = QPushButton("Fermer")
        close_btn.setObjectName("ghost")
        close_btn.clicked.connect(self.reject)
        self._save_btn = QPushButton("Enregistrer")
        self._save_btn.setObjectName("primary")
        self._save_btn.setMinimumWidth(130)
        self._save_btn.clicked.connect(self._save)
        fh.addWidget(close_btn)
        fh.addWidget(self._save_btn)
        outer.addWidget(footer)
        # Entree dans un champ de saisie ne doit cliquer aucun bouton
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)

    @staticmethod
    def _section(lay: QVBoxLayout, text: str):
        lay.addWidget(_label(text.upper(), "section"))

    # -- Contrôles --------------------------------------------------------------
    def _page_controls(self, lay: QVBoxLayout):
        self._section(lay, "Clavier")
        card = _Card()
        self._key_edit = KeyCap(self._cfg.get("hotkey", "f17"))
        self._cap_key_edit = KeyCap(self._cfg.get("capture_hotkey", "f18"))
        self._key_edit.clicked.connect(lambda: self._start_key_capture("hotkey"))
        self._cap_key_edit.clicked.connect(lambda: self._start_key_capture("capture_hotkey"))
        # alias conserves pour la logique d'activation pendant une capture
        self._key_btn, self._cap_key_btn = self._key_edit, self._cap_key_edit
        card.row("Parler à ARIA", "Maintenir la touche pendant que tu parles.", self._key_edit)
        card.row("Capture d'écran → prix", "Analyse immédiate de l'écran (magasins, terminaux).",
                 self._cap_key_edit)
        lay.addWidget(card)
        self._capture_status = _label("", "note")
        lay.addWidget(self._capture_status)

        self._section(lay, "Joystick")
        jcard = _Card()

        joys = list_joysticks()

        def _populate_combo(cb):
            cb.setMinimumWidth(260)
            cb.addItem("Aucun", -1)
            for label in joys:
                try:
                    idx = int(label.split(":", 1)[0])
                except ValueError:
                    continue
                cb.addItem(label, idx)

        # Périphérique et bouton 1 (principal)
        self._joy_combo = QComboBox()
        _populate_combo(self._joy_combo)
        self._joy_btn_spin = QSpinBox()
        self._joy_btn_spin.setRange(0, 127)
        self._joy_btn_spin.setPrefix("Bouton ")
        self._joy_btn_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._joy_btn_spin.setFixedWidth(110)
        self._joy_capture_btn = QPushButton("Détecter")
        self._joy_capture_btn.clicked.connect(lambda: self._start_joy_capture("joystick"))

        binding = self._cfg.get("joystick_binding")
        if binding:
            i = self._joy_combo.findData(binding.get("joy", -1))
            if i < 0:   # joystick configure mais debranche : on le garde visible
                self._joy_combo.addItem(f"{binding.get('joy')}: (non connecté)", binding.get("joy"))
                i = self._joy_combo.count() - 1
            self._joy_combo.setCurrentIndex(i)
            self._joy_btn_spin.setValue(int(binding.get("button", 0)))
        self._joy_combo.currentIndexChanged.connect(self._refresh_state)
        self._joy_btn_spin.valueChanged.connect(self._refresh_state)

        jcard.row("Périphérique 1 (principal)", "Aucun joystick détecté." if not joys
                  else "Joystick dont un bouton sert à parler.", self._joy_combo)
        jcard.row("Bouton pour parler (1)", "« Détecter » puis appuie sur le premier bouton.",
                  self._joy_btn_spin, self._joy_capture_btn)

        # Périphérique et bouton 2 (secondaire / HOTAS)
        self._joy_combo_2 = QComboBox()
        _populate_combo(self._joy_combo_2)
        self._joy_btn_spin_2 = QSpinBox()
        self._joy_btn_spin_2.setRange(0, 127)
        self._joy_btn_spin_2.setPrefix("Bouton ")
        self._joy_btn_spin_2.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._joy_btn_spin_2.setFixedWidth(110)
        self._joy_capture_btn_2 = QPushButton("Détecter")
        self._joy_capture_btn_2.clicked.connect(lambda: self._start_joy_capture("joystick_2"))

        binding_2 = self._cfg.get("joystick_binding_2")
        if binding_2:
            i2 = self._joy_combo_2.findData(binding_2.get("joy", -1))
            if i2 < 0:
                self._joy_combo_2.addItem(f"{binding_2.get('joy')}: (non connecté)", binding_2.get("joy"))
                i2 = self._joy_combo_2.count() - 1
            self._joy_combo_2.setCurrentIndex(i2)
            self._joy_btn_spin_2.setValue(int(binding_2.get("button", 0)))
        self._joy_combo_2.currentIndexChanged.connect(self._refresh_state)
        self._joy_btn_spin_2.valueChanged.connect(self._refresh_state)

        jcard.row("Périphérique 2 (secondaire)", "Optionnel : second périphérique HOTAS (ex. throttle ou second manche).",
                  self._joy_combo_2)
        jcard.row("Bouton pour parler (2)", "« Détecter » puis appuie sur le second bouton.",
                  self._joy_btn_spin_2, self._joy_capture_btn_2)

        lay.addWidget(jcard)
        lay.addWidget(_label("Pendant une détection, la touche ou le bouton pressé est seulement "
                             "enregistré : il ne lance ni la voix ni la capture d'écran.", "note", wrap=True))

    # -- Voix -------------------------------------------------------------------
    def _page_voice(self, lay: QVBoxLayout):
        self._section(lay, "Synthèse vocale")
        card = _Card()
        self._tts_combo = QComboBox()
        self._tts_combo.setMinimumWidth(280)
        self._tts_combo.addItem("Auto — Edge en jeu, Kokoro sinon", "auto")
        self._tts_combo.addItem("Kokoro — local, haute qualité", "kokoro")
        self._tts_combo.addItem("Edge-TTS — Microsoft, rapide", "edge")
        self._tts_combo.addItem("Piper — local, léger", "piper")
        i = self._tts_combo.findData(self._cfg.get("tts_engine", "kokoro"))
        self._tts_combo.setCurrentIndex(max(i, 0))
        self._tts_combo.currentIndexChanged.connect(self._refresh_state)
        card.row("Moteur de voix", "Kokoro sature le CPU en jeu : Auto bascule sur Edge quand "
                 "Star Citizen tourne. Les alertes et réponses sur ton vaisseau utilisent toujours "
                 "une voix locale (Kokoro ou Piper).", self._tts_combo)
        self._tts_test_btn = QPushButton("▶  Écouter")
        self._tts_test_btn.clicked.connect(self._test_tts)
        test_row = card.row("Tester la voix", "Lit une phrase avec le moteur sélectionné.",
                            self._tts_test_btn)
        self._tts_result = test_row.desc_label
        lay.addWidget(card)

        self._section(lay, "Reconnaissance vocale")
        mcard = _Card()
        self._mic_btn = QPushButton("●  Enregistrer 3 s")
        self._mic_btn.clicked.connect(self._test_mic)
        mic_row = mcard.row("Tester le micro", "Affiche la durée captée, le niveau et la "
                            "transcription Groq.", self._mic_btn)
        self._mic_result = mic_row.desc_label
        self._mic_result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._prefilter_chk = ToggleSwitch()
        self._prefilter_chk.setChecked(bool(self._cfg.get("local_whisper_prefilter")))
        self._prefilter_chk.toggled.connect(self._refresh_state)
        mcard.row("Pré-filtre local (expérimental)", "faster-whisper en parallèle de Groq : "
                  "réponse plus rapide aux commandes connues. Utilise le CPU.", self._prefilter_chk)
        lay.addWidget(mcard)

    # -- Overlay ----------------------------------------------------------------
    def _page_overlay(self, lay: QVBoxLayout):
        self._section(lay, "Affichage")
        card = _Card()
        self._font_slider, font_val = self._slider(8, 14, 1, self._cfg.get("font_size", 8),
                                                   lambda v: f"{v} pt")
        self._fade_slider, fade_val = self._slider(0, 300, 5, self._cfg.get("overlay_fade_seconds", 30),
                                                   lambda v: "Jamais" if v == 0 else f"{v} s")
        card.row("Taille du texte", "Texte des réponses dans l'overlay.", self._font_slider, font_val)
        card.row("Effacement de la réponse", "Délai avant que la réponse disparaisse.",
                 self._fade_slider, fade_val)
        lay.addWidget(card)

    def _slider(self, lo, hi, step, value, fmt):
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setSingleStep(step)
        s.setPageStep(step)
        s.setFixedWidth(200)
        s.setValue(int(value))
        lbl = _label(fmt(s.value()), "rowTitle")
        lbl.setFixedWidth(56)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def changed(v):
            if step > 1 and v % step:
                s.setValue(round(v / step) * step)
                return
            lbl.setText(fmt(v))
            self._refresh_state()
        s.valueChanged.connect(changed)
        return s, lbl

    # -- Télémétrie -------------------------------------------------------------
    def _page_telemetry(self, lay: QVBoxLayout):
        self._section(lay, "Connexion au jeu")
        card = _Card()
        self._telemetry_chk = ToggleSwitch()
        self._telemetry_chk.setChecked(bool(self._cfg.get("telemetry_enabled", True)))
        self._telemetry_chk.toggled.connect(self._refresh_state)
        card.row("Télémétrie officielle", "Lecture seule : ARIA reçoit les valeurs du jeu, sans rien "
                 "lui envoyer comme action.", self._telemetry_chk)
        self._passphrase_edit = QLineEdit(str(self._cfg.get("telemetry_passphrase") or ""))
        self._passphrase_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._passphrase_edit.setObjectName("mono")
        self._passphrase_edit.setPlaceholderText("à recopier depuis le jeu")
        self._passphrase_edit.setMinimumWidth(220)
        self._passphrase_edit.textChanged.connect(self._refresh_state)
        self._passphrase_show = QPushButton("Afficher")
        self._passphrase_show.setCheckable(True)
        self._passphrase_show.toggled.connect(self._toggle_passphrase)
        card.row("Phrase de passe", "Reste sur ce PC.", self._passphrase_edit, self._passphrase_show)
        self._telemetry_port = _Spin()
        self._telemetry_port.setRange(1024, 65535)
        self._telemetry_port.setFixedWidth(100)
        self._telemetry_port.setValue(int(self._cfg.get("telemetry_port") or telemetry.DEFAULT_PORT))
        self._telemetry_port.valueChanged.connect(self._refresh_state)
        card.row("Port", f"{telemetry.DEFAULT_PORT} par défaut, sur ce PC uniquement.",
                 self._telemetry_port)
        lay.addWidget(card)

        self._section(lay, "État")
        scard = _Card()
        self._telemetry_chip = QLabel("")
        status_row = scard.row("Connexion", " ", self._telemetry_chip)
        self._telemetry_status = status_row.desc_label
        self._telemetry_test_btn = QPushButton("Tester")
        self._telemetry_test_btn.clicked.connect(self._test_telemetry)
        test_row = scard.row("Tester la connexion", "Essaie le port et la phrase ci-dessus (jusqu'à "
                             "8 s), sans les enregistrer.", self._telemetry_test_btn)
        self._telemetry_result = test_row.desc_label
        self._panel_chk = ToggleSwitch()
        overlay = self.parent()
        self._panel_chk.setEnabled(hasattr(overlay, "set_telemetry_panel"))
        self._sync_panel_toggle()
        self._panel_chk.toggled.connect(self._toggle_telemetry_panel)
        scard.row("Panneau télémétrie", "Valeurs en direct dans une petite fenêtre au-dessus du jeu "
                  "(effet immédiat).", self._panel_chk)
        lay.addWidget(scard)
        self._refresh_telemetry_status()

        self._section(lay, "Activer dans le jeu")
        hcard = _Card()
        hcard.row("1. Activer", "Dans Star Citizen : Options > Comms, FOIP, VR & Head Tracking, puis mets "
                  "« Game Telemetry » sur Yes.")
        hcard.row("2. Recopier la phrase de passe", "Copie celle affichée dans ces options dans le champ "
                  "ci-dessus, puis Enregistrer.")
        help_btn = QPushButton("Ouvrir")
        help_btn.setMinimumWidth(110)
        help_btn.clicked.connect(lambda: self._notice_jump("telemetrie"))
        hcard.row("Tes données restent sur ton PC", "Les valeurs de télémétrie et la phrase de passe ne "
                  "sont envoyées ni à l'IA ni à un service en ligne. Détails dans la Notice.", help_btn)
        lay.addWidget(hcard)

    # -- Alertes ----------------------------------------------------------------
    def _page_alerts(self, lay: QVBoxLayout):
        values = telemetry.thresholds_from(self._cfg)
        self._alert_spins: dict[str, QSpinBox] = {}
        for title, note, entries in _ALERT_CARDS:
            self._section(lay, title)
            card = _Card()
            for name, label, desc in entries:
                top = settings_model.EDITABLE["alert_" + name][1][1]   # 100 = pourcentage
                spin = _Spin()
                spin.setRange(0, top)
                spin.setSuffix(" %" if top == 100 else "")
                spin.setSpecialValueText("Désactivée")   # affiche a 0
                spin.setFixedWidth(120)
                spin.setAlignment(Qt.AlignmentFlag.AlignRight)
                spin.setValue(int(values[name]))
                spin.valueChanged.connect(self._refresh_state)
                self._alert_spins[name] = spin
                card.row(label, desc, spin)
            lay.addWidget(card)
            if note:
                lay.addWidget(_label(note, "note", wrap=True))

        self._section(lay, "Missile")
        mcard = _Card()
        self._missile_chk = ToggleSwitch()
        self._missile_chk.setChecked(bool(values["missile"]))
        self._missile_chk.toggled.connect(self._refresh_state)
        mcard.row("Alerte missile", "Annonce urgente quand le voyant missile du vaisseau s'allume.",
                  self._missile_chk)
        lay.addWidget(mcard)

    # -- Commandes & profil -------------------------------------------------------
    def _page_commands(self, lay: QVBoxLayout):
        self._section(lay, "Configuration — effet immédiat")
        card = _Card()
        btn = QPushButton("Configurer…")
        btn.clicked.connect(self._open_bindings)
        r = card.row("Commandes vocales Star Citizen", "", btn)
        self._bindings_lbl = _label("", "rowDesc", wrap=True)
        r.layout().itemAt(0).layout().addWidget(self._bindings_lbl)
        pbtn = QPushButton("Configurer…")
        pbtn.clicked.connect(self._open_profile)
        r = card.row("Profil pilote", "", pbtn)
        self._profile_lbl = _label("", "rowDesc", wrap=True)
        r.layout().itemAt(0).layout().addWidget(self._profile_lbl)
        lay.addWidget(card)
        self._refresh_bindings_label()
        self._refresh_profile_label()
        lay.addWidget(_label("Le profil pilote est injecté dans chaque requête à l'IA. "
                             "Ces fenêtres enregistrent leurs propres modifications.", "note", wrap=True))

        self._section(lay, "Auto-destruction & sécurité vaisseau")
        sd_card = _Card()

        self._sd_combo = QComboBox()
        self._sd_combo.setEditable(True)
        self._sd_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._sd_combo.setMinimumWidth(260)
        self._sd_combo.lineEdit().setPlaceholderText("Nom du vaisseau (ex. Polaris)")
        sd_card.row("Vaisseau", "Vaisseau actuel, ou déjà réglé. Tu peux aussi taper un nom.",
                    self._sd_combo)

        self._sd_spin = _Spin()
        self._sd_spin.setRange(5, 300)
        self._sd_spin.setSuffix(" s")
        self._sd_spin.setFixedWidth(90)
        self._sd_reset_btn = QPushButton("Rétablir par défaut")

        spin_container = QWidget()
        spin_lay = QHBoxLayout(spin_container)
        spin_lay.setContentsMargins(0, 0, 0, 0)
        spin_lay.setSpacing(8)
        spin_lay.addWidget(self._sd_spin)
        spin_lay.addWidget(self._sd_reset_btn)

        sd_row = sd_card.row("Compte à rebours", "", spin_container)
        self._sd_desc_lbl = _label("", "rowDesc", wrap=True)
        sd_row.layout().itemAt(0).layout().addWidget(self._sd_desc_lbl)
        lay.addWidget(sd_card)

        self._refresh_sd_ships()
        self._sd_combo.currentTextChanged.connect(self._update_sd_ui)
        self._sd_spin.valueChanged.connect(self._on_sd_time_changed)
        self._sd_reset_btn.clicked.connect(self._on_sd_reset_default)
        self._update_sd_ui()

    def _refresh_sd_ships(self):
        current = self_destruct.current_ship_name()
        ships = sorted(self_destruct.list_durations(), key=str.lower)
        if current:
            ships = [current] + [n for n in ships if n.lower() != current.lower()]
        self._sd_combo.clear()
        self._sd_combo.addItems(ships)

    def _sd_selection(self) -> tuple[str, int | None]:
        """(nom sous lequel enregistrer, durée choisie ou None) du vaisseau affiché."""
        ship = self._sd_combo.currentText().strip()
        for name, seconds in self_destruct.list_durations().items():
            if name.lower() == ship.lower():
                return name, int(seconds)
        return ship, None

    def _update_sd_ui(self, *_):
        ship, custom = self._sd_selection()
        self._sd_spin.setEnabled(bool(ship))
        self._sd_reset_btn.setEnabled(custom is not None)
        if not ship:
            self._sd_desc_lbl.setText("Aucun vaisseau détecté : tape son nom pour régler sa durée.")
            self._sd_reset_btn.setText("Valeur par défaut")
            return
        default = self_destruct.resolve_default_seconds(ship)
        self._sd_spin.blockSignals(True)
        self._sd_spin.setValue(custom if custom is not None else default)
        self._sd_spin.blockSignals(False)
        if custom is not None:
            self._sd_desc_lbl.setText(f"Temps personnalisé : {custom} s (valeur par défaut : {default} s).")
            self._sd_reset_btn.setText(f"Rétablir défaut ({default} s)")
        else:
            self._sd_desc_lbl.setText(f"Temps par défaut : {default} s. Modifie si nécessaire.")
            self._sd_reset_btn.setText("Valeur par défaut active")

    def _on_sd_time_changed(self, seconds: int):
        ship, _ = self._sd_selection()
        if ship:
            self_destruct.set_duration(ship, seconds)
            self._update_sd_ui()

    def _on_sd_reset_default(self):
        ship, _ = self._sd_selection()
        if ship:
            self_destruct.delete_duration(ship)
            self._update_sd_ui()

    # -- Jeu --------------------------------------------------------------------
    def _page_game(self, lay: QVBoxLayout):
        self._section(lay, "Fichiers Star Citizen")
        card = _Card()
        self._ss_edit = QLineEdit(self._cfg.get("screenshot_folder", ""))
        self._gamelog_edit = QLineEdit(self._cfg.get("gamelog_path", ""))
        for title, edit, browse in (("Dossier des captures", self._ss_edit, self._browse_folder),
                                    ("Game.log", self._gamelog_edit, self._browse_gamelog)):
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 12, 0, 12)
            v.setSpacing(8)
            head = QHBoxLayout()
            head.addWidget(_label(title, "rowTitle"))
            head.addStretch()
            chip = QLabel("")
            head.addWidget(chip)
            v.addLayout(head)
            line = QHBoxLayout()
            line.addWidget(edit, 1)
            b = QPushButton("Parcourir…")
            b.clicked.connect(browse)
            line.addWidget(b)
            v.addLayout(line)
            card.add(w)
            edit.textChanged.connect(self._refresh_state)
            if edit is self._ss_edit:
                self._ss_status = chip
            else:
                self._gamelog_status = chip
        lay.addWidget(card)

        self._section(lay, "Moniteur")
        mcard = _Card()
        self._monitor_spin = QSpinBox()
        self._monitor_spin.setRange(1, 8)
        self._monitor_spin.setFixedWidth(80)
        self._monitor_spin.setValue(int(self._cfg.get("capture_monitor", 1)))
        self._monitor_spin.valueChanged.connect(self._refresh_state)
        mcard.row("Moniteur de capture (secours)", "Pour la touche de capture (lecture des prix). L'écran "
                  "du jeu est d'abord reconnu par sa résolution (« game_resolution » dans config.json) ; ce "
                  "numéro ne sert qu'en secours.", self._monitor_spin)
        lay.addWidget(mcard)

    # -- Intégrations -------------------------------------------------------------
    def _page_integrations(self, lay: QVBoxLayout):
        from core import starhead, xeneon_bridge
        self._section(lay, "StarHead — données Star Citizen en ligne")
        scard = _Card()
        self._starhead_chk = ToggleSwitch()
        self._starhead_chk.setChecked(bool(self._cfg.get("starhead_enabled", True)))
        self._starhead_chk.toggled.connect(self._refresh_state)
        scard.row("StarHead", "Données Star Citizen en ligne pour l'IA : vaisseaux, équipement, "
                  "commerce, minage, crafting, lieux. Service gratuit de Wingman AI, sans clé ; "
                  "réponses en anglais traduites par ARIA. Avec Claude seulement.", self._starhead_chk)
        self._starhead_tools = starhead.enabled_names(self._cfg)
        choose_btn = QPushButton("Choisir…")
        choose_btn.clicked.connect(self._choose_starhead_tools)
        tools_row = scard.row("Outils disponibles", "", choose_btn)
        self._starhead_tools_lbl = tools_row.title_label
        self._starhead_tools_desc = _label("", "rowDesc", wrap=True)
        tools_row.layout().itemAt(0).layout().addWidget(self._starhead_tools_desc)
        self._refresh_starhead_tools_label()
        self._starhead_test_btn = QPushButton("Tester")
        self._starhead_test_btn.clicked.connect(self._test_starhead)
        test_row = scard.row("Tester la connexion", "Demande la fiche du Carrack au serveur StarHead.",
                             self._starhead_test_btn)
        self._starhead_result = test_row.desc_label
        lay.addWidget(scard)

        self._section(lay, "Corsair XENEON EDGE")
        card = _Card()
        self._xeneon_chk = ToggleSwitch()
        self._xeneon_chk.setChecked(bool(self._cfg.get("xeneon_bridge_enabled")))
        self._xeneon_chk.toggled.connect(self._refresh_state)
        state = QLabel("")
        if xeneon_bridge.is_running():
            _set_chip(state, True, f"En écoute · port {xeneon_bridge.current_port()}")
        else:
            _set_chip(state, None, "Arrêté")
        card.row("Dashboard compagnon", "Pont HTTP local (127.0.0.1 uniquement) lu par le widget iCUE.",
                 state, self._xeneon_chk)
        self._xeneon_port = QSpinBox()
        self._xeneon_port.setRange(1024, 65535)
        self._xeneon_port.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._xeneon_port.setFixedWidth(100)
        self._xeneon_port.setValue(int(self._cfg.get("xeneon_bridge_port", xeneon_bridge.DEFAULT_PORT)))
        self._xeneon_port.valueChanged.connect(self._refresh_state)
        card.row("Port", "Doit être identique à la propriété « bridgePort » du widget dans iCUE.",
                 self._xeneon_port)
        self._token_edit = QLineEdit(self._cfg.get("xeneon_bridge_token") or "")
        self._token_edit.setReadOnly(True)
        self._token_edit.setObjectName("mono")
        self._token_edit.setMinimumWidth(250)
        self._token_edit.setPlaceholderText("généré au démarrage du pont")
        copy_btn = QPushButton("Copier")
        copy_btn.clicked.connect(self._copy_token)
        regen_btn = QPushButton("Régénérer")
        regen_btn.clicked.connect(self._regenerate_token)
        token_row = card.row("Jeton du widget", "À recopier une fois dans la propriété « Jeton » du "
                             "widget ARIA dans iCUE. Sans lui, le pont refuse toute requête.",
                             self._token_edit, copy_btn, regen_btn)
        self._token_msg = token_row.desc_label
        lay.addWidget(card)

    # -- Coût API -----------------------------------------------------------------
    def _page_cost(self, lay: QVBoxLayout):
        kpis = QHBoxLayout()
        kpis.setSpacing(12)
        self._kpi = {}
        self._kpi_sub = {}
        for key, label in (("total", "Total estimé"), ("claude", "Claude (Anthropic)"),
                           ("groq", "Groq (transcription)")):
            c = QFrame()
            c.setObjectName("card")
            v = QVBoxLayout(c)
            v.setContentsMargins(18, 14, 18, 14)
            v.setSpacing(2)
            val = _label("", "kpiValue")
            v.addWidget(val)
            v.addWidget(_label(label, "kpiLabel"))
            sub = _label("", "note")
            v.addWidget(sub)
            self._kpi[key] = val
            self._kpi_sub[key] = sub
            kpis.addWidget(c, 1)
        lay.addLayout(kpis)
        self._section(lay, "Claude — répartition par usage")
        self._cost_card = _Card()
        lay.addWidget(self._cost_card)
        self._section(lay, "Groq — transcription de ta voix")
        self._groq_card = _Card()
        self._groq_calls = _label("", "rowTitle")
        self._groq_audio = _label("", "rowTitle")
        self._groq_billed = _label("", "rowTitle")
        self._groq_card.row("Transcriptions", "Une par appui sur la touche ou le bouton pour parler "
                            "(et par test micro).", self._groq_calls)
        self._groq_card.row("Durée d'audio", "Temps de parole réellement envoyé.", self._groq_audio)
        self._groq_card.row("Durée facturée", f"Groq facture au minimum {GROQ_MIN_BILLED_S:g} s par "
                            "transcription : une commande de 2 s compte pour 10 s.", self._groq_billed)
        lay.addWidget(self._groq_card)
        self._cost_since = _label("", "note", wrap=True)
        lay.addWidget(self._cost_since)
        row = QHBoxLayout()
        row.addStretch()
        reset_btn = QPushButton("Remettre à zéro…")
        reset_btn.setObjectName("danger")
        reset_btn.clicked.connect(self._reset_cost)
        row.addWidget(reset_btn)
        lay.addLayout(row)
        self._cost_items: list[tuple[QLabel, QLabel]] = []
        self._refresh_cost()

    # -- IA et clés ---------------------------------------------------------------
    def _page_ai(self, lay: QVBoxLayout):
        def field(placeholder: str, secret: bool = False) -> QLineEdit:
            edit = QLineEdit()
            edit.setObjectName("mono")
            edit.setPlaceholderText(placeholder)
            edit.setMinimumWidth(200)
            if secret:
                edit.setEchoMode(QLineEdit.EchoMode.Password)
            return edit

        self._section(lay, "Intelligence artificielle")
        card = _Card()
        self._ai_combo = QComboBox()
        self._ai_combo.setMinimumWidth(280)
        for p in providers.PROVIDERS.values():
            self._ai_combo.addItem(p.label, p.id)
        self._ai_combo.setCurrentIndex(self._ai_combo.findData(providers.current_id(self._cfg)))
        card.row("Service d'IA", "", self._ai_combo)
        self._ai_key_chip = QLabel("")
        self._ai_key_edit = field("Coller la clé ici", secret=True)
        self._ai_key_btn = QPushButton("Créer ma clé")
        self._ai_key_btn.clicked.connect(self._open_key_page)
        card.row("Clé du service", "", self._ai_key_chip, self._ai_key_edit, self._ai_key_btn)
        self._ai_model_edit = field("")
        self._ai_model_edit.setText(self._cfg.get("ai_model", ""))
        card.row("Modèle", "Laisser vide pour le modèle conseillé.", self._ai_model_edit)
        self._ai_url_edit = field("https://…/v1")
        self._ai_url_edit.setText(self._cfg.get("ai_base_url", ""))
        card.row("Adresse", "Seulement pour « Autre service ».", self._ai_url_edit)
        self._ai_test_btn = QPushButton("Tester")
        self._ai_test_btn.clicked.connect(self._test_ai)
        self._ai_test_row = card.row("Essayer", "Envoie une courte phrase au service.", self._ai_test_btn)
        lay.addWidget(card)
        self._ai_help = _label("", "note", wrap=True)
        lay.addWidget(self._ai_help)

        self._section(lay, "Compréhension de ta voix")
        vcard = _Card()
        self._stt_combo = QComboBox()
        self._stt_combo.setMinimumWidth(280)
        for key, text in (("auto", "Automatique"),
                          ("local", "Toujours sur ce PC"),
                          ("groq", "Groq (clé gratuite)")):
            self._stt_combo.addItem(text, key)
        self._stt_combo.setCurrentIndex(self._stt_combo.findData(self._cfg.get("stt_engine", "auto")))
        vcard.row("Voix → texte", "Automatique : Groq si sa clé est là, sinon ce PC (sans clé ni limite).", self._stt_combo)
        self._voice_key_chip = QLabel("")
        self._voice_key_edit = field("Coller la clé Groq", secret=True)
        vcard.row("Clé Groq pour la voix", "Facultative.", self._voice_key_chip, self._voice_key_edit)
        lay.addWidget(vcard)
        self._key_note = _label("Les clés restent sur ce PC, dans le fichier .env, et ne sont jamais "
                                "réaffichées. « Enregistrer » les prend en compte tout de suite.",
                                "note", wrap=True)
        lay.addWidget(self._key_note)

        self._ai_combo.currentIndexChanged.connect(self._on_provider_changed)
        self._stt_combo.currentIndexChanged.connect(self._refresh_state)
        for edit in (self._ai_key_edit, self._voice_key_edit, self._ai_model_edit, self._ai_url_edit):
            edit.textChanged.connect(self._refresh_state)
        self._refresh_ai_fields()

    def _ai_provider(self):
        return providers.PROVIDERS[self._ai_combo.currentData()]

    def _on_provider_changed(self, *_):
        # Ne jamais garder une clé ou un modèle tapés pour un autre service
        self._ai_key_edit.clear()
        self._ai_model_edit.clear()
        self._refresh_ai_fields()
        self._refresh_state()

    def _refresh_ai_fields(self):
        p = self._ai_provider()
        self._ai_help.setText(p.help)
        self._ai_key_edit.setEnabled(bool(p.key_env))
        self._ai_key_btn.setEnabled(bool(p.key_url))
        self._ai_key_btn.setText("Créer ma clé" if p.key_env else "Télécharger")
        self._ai_model_edit.setPlaceholderText(p.chat or "Nom du modèle")
        self._ai_url_edit.setEnabled(p.id == "custom")
        if p.key_env:
            present = bool(os.environ.get(p.key_env))
            _set_chip(self._ai_key_chip, present, "présente" if present else "absente")
        else:
            _set_chip(self._ai_key_chip, None, "inutile")
        groq_present = bool(os.environ.get("GROQ_API_KEY"))
        _set_chip(self._voice_key_chip, groq_present, "présente" if groq_present else "absente")
        # La clé Groq se saisit déjà au-dessus quand Groq est le service d'IA
        self._voice_key_edit.setEnabled(p.id != "groq")

    def _open_key_page(self):
        url = self._ai_provider().key_url
        if url:
            webbrowser.open(url)

    def _test_ai(self):
        p = self._ai_provider()
        key = self._ai_key_edit.text().strip() or (os.environ.get(p.key_env, "") if p.key_env else "")
        model = self._ai_model_edit.text().strip()
        url = self._ai_url_edit.text().strip().rstrip("/") if p.id == "custom" else ""
        self._ai_test_btn.setEnabled(False)
        self._ai_test_row.desc_label.setText("Essai en cours…")

        def run():
            self._ai_test_done.emit(llm.test_connection(p.id, key, model, url))

        threading.Thread(target=run, daemon=True, name="settings-ai-test").start()

    def _on_ai_test_done(self, text: str):
        self._ai_test_row.desc_label.setText(text)
        self._ai_test_btn.setEnabled(True)

    def _typed_keys(self) -> dict:
        keys = {}
        p = self._ai_provider()
        if p.key_env and self._ai_key_edit.text().strip():
            keys[p.key_env] = self._ai_key_edit.text().strip()
        if p.id != "groq" and self._voice_key_edit.text().strip():
            keys["GROQ_API_KEY"] = self._voice_key_edit.text().strip()
        return keys

    # -- Avancé -------------------------------------------------------------------
    def _page_advanced(self, lay: QVBoxLayout):
        self._section(lay, "Données")
        dcard = _Card()
        data_dir = str(config.data_dir())
        open_btn = QPushButton("Ouvrir le dossier")
        open_btn.clicked.connect(lambda: os.startfile(data_dir))
        dcard.row("Dossier des données", data_dir, open_btn)
        lay.addWidget(dcard)
        lay.addWidget(_label("Pour le déplacer : clé « data_dir » dans config.json, puis redémarrer "
                             "ARIA.", "note", wrap=True))

    def show_page(self, title: str):
        self._nav.setCurrentRow(self.PAGES.index(title))

    # -- Notice -------------------------------------------------------------------
    def _page_notice(self, lay: QVBoxLayout):
        from ui.notice_content import SECTIONS
        # Sommaire en grille (une rangee unique elargissait la page au-dela de la
        # fenetre et coupait tous les textes a droite)
        from PyQt6.QtWidgets import QGridLayout
        short = {"telemetrie": "Télémétrie", "alertes": "Alertes", "questions": "Questions",
                 "limites": "Limites", "prix": "Prix", "projet": "Non officiel"}
        toc = QGridLayout()
        toc.setHorizontalSpacing(8)
        toc.setVerticalSpacing(8)
        self._notice_anchors: dict[str, QWidget] = {}
        for i, (anchor, title, _, _) in enumerate(SECTIONS):
            b = QPushButton(short.get(anchor, title))
            b.setObjectName("tocChip")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, a=anchor: self._notice_jump(a))
            toc.addWidget(b, i // 3, i % 3)
        lay.addLayout(toc)
        for anchor, title, intro, entries in SECTIONS:
            head = _label(title.upper(), "section")
            lay.addWidget(head)
            self._notice_anchors[anchor] = head
            lay.addWidget(_label(intro, "rowDesc", wrap=True))
            card = _Card()
            for name, text in entries:
                card.row(name, text)
            lay.addWidget(card)

    def _notice_jump(self, anchor: str):
        """Ouvre la page Notice et fait defiler jusqu'a la section `anchor`."""
        idx = self.PAGES.index("Notice")
        self._nav.setCurrentRow(idx)
        target = self._notice_anchors.get(anchor)
        if target is None:
            return
        scroll = self._page_scrolls[idx]
        QTimer.singleShot(0, lambda: scroll.verticalScrollBar().setValue(max(0, target.y() - 12)))

    # ── Valeurs / état ───────────────────────────────────────────────────────
    def _collect(self) -> dict:
        joy = self._joy_combo.currentData()
        joy_2 = self._joy_combo_2.currentData()
        values = {
            "hotkey": self._key_edit.value().strip(),
            "capture_hotkey": self._cap_key_edit.value().strip(),
            "joystick_binding": ({"joy": int(joy), "button": self._joy_btn_spin.value()}
                                 if joy is not None and joy >= 0 else None),
            "joystick_binding_2": ({"joy": int(joy_2), "button": self._joy_btn_spin_2.value()}
                                   if joy_2 is not None and joy_2 >= 0 else None),
            "tts_engine": self._tts_combo.currentData(),
            "local_whisper_prefilter": self._prefilter_chk.isChecked(),
            "font_size": self._font_slider.value(),
            "overlay_fade_seconds": self._fade_slider.value(),
            "telemetry_enabled": self._telemetry_chk.isChecked(),
            "telemetry_port": self._telemetry_port.value(),
            "telemetry_passphrase": self._passphrase_edit.text().strip(),
            "alert_missile": self._missile_chk.isChecked(),
            "screenshot_folder": self._ss_edit.text().strip(),
            "gamelog_path": self._gamelog_edit.text().strip(),
            "capture_monitor": self._monitor_spin.value(),
            "xeneon_bridge_enabled": self._xeneon_chk.isChecked(),
            "xeneon_bridge_port": self._xeneon_port.value(),
            "starhead_enabled": self._starhead_chk.isChecked(),
            "starhead_tools": list(self._starhead_tools),
            "ai_provider": self._ai_combo.currentData(),
            "ai_model": self._ai_model_edit.text().strip(),
            "ai_base_url": self._ai_url_edit.text().strip().rstrip("/"),
            "stt_engine": self._stt_combo.currentData(),
        }
        values.update({"alert_" + name: spin.value() for name, spin in self._alert_spins.items()})
        return values

    def _problems(self, values: dict) -> list[str]:
        """Erreurs bloquantes (Enregistrer grise) -- regles communes avec l'ecran
        Xeneon (core/settings_model.py)."""
        return settings_model.problems(values)

    def _refresh_state(self, *_):
        values = self._collect()
        ss_ok = Path(values["screenshot_folder"]).is_dir()
        _set_chip(self._ss_status, ss_ok, "Trouvé" if ss_ok else "Introuvable")
        gl_ok = Path(values["gamelog_path"]).is_file()
        _set_chip(self._gamelog_status, gl_ok if gl_ok else None,
                  "Trouvé" if gl_ok else "Introuvable — normal si le jeu n'a jamais été lancé")
        probs = self._problems(values)
        warns = settings_model.warnings(values)
        dirty = values != getattr(self, "_initial", values) or bool(self._typed_keys())
        if probs:
            name, text = "msgBad", "✕  " + " ".join(probs)
        elif warns:
            name, text = "msgWarn", "!  " + " ".join(warns)
        elif dirty:
            name, text = "msgInfo", "Modifications non enregistrées"
        else:
            name, text = "msgInfo", ""
        self._problem_lbl.setObjectName(name)
        self._problem_lbl.setText(text)
        self._problem_lbl.style().unpolish(self._problem_lbl)
        self._problem_lbl.style().polish(self._problem_lbl)
        self._save_btn.setEnabled(dirty and not probs)

    # ── Capture touche / bouton ──────────────────────────────────────────────
    def _start_key_capture(self, target: str):
        self._cancel_capture()
        self._capture_target = target
        cap = self._key_edit if target == "hotkey" else self._cap_key_edit
        for b in (self._key_edit, self._cap_key_edit, self._joy_capture_btn, self._joy_capture_btn_2):
            b.setEnabled(b is cap)
        cap.setCapturing(True)
        self._capture_status.setText("Appuie sur la touche à utiliser — Échap ou 10 s pour annuler.")
        emit = lambda k: self._key_captured.emit(target, k)   # noqa: E731
        if hotkey.is_running():
            hotkey.capture_next_key(emit)
        else:
            # Service raccourcis arrete : listener temporaire, toujours relaye par signal
            from pynput import keyboard as kb

            def on_press(key):
                emit(hotkey.key_to_str(key))
                return False
            self._fallback_listener = kb.Listener(on_press=on_press)
            self._fallback_listener.start()
        self._capture_timeout.start(10_000)

    def _start_joy_capture(self, target: str = "joystick"):
        self._cancel_capture()
        if not hotkey.is_running():
            self._capture_status.setText("Service des raccourcis arrêté : détection joystick impossible.")
            return
        self._capture_target = target
        for b in (self._key_edit, self._cap_key_edit, self._joy_capture_btn, self._joy_capture_btn_2):
            b.setEnabled(False)
        active_btn = self._joy_capture_btn_2 if target == "joystick_2" else self._joy_capture_btn
        active_btn.setText("Appuie…")
        hotkey.capture_next_button(lambda j, b: self._button_captured.emit(j, b))
        self._capture_timeout.start(10_000)

    def _on_key_captured(self, target: str, key: str):
        if key == "esc":   # Echap annule (plus pratique que d'attendre le delai)
            self._cancel_capture()
            return
        (self._key_edit if target == "hotkey" else self._cap_key_edit).setValue(key)
        self._capture_status.setText("")
        self._end_capture()

    def _on_button_captured(self, joy: int, button: int):
        target = self._capture_target
        combo = self._joy_combo_2 if target == "joystick_2" else self._joy_combo
        spin = self._joy_btn_spin_2 if target == "joystick_2" else self._joy_btn_spin
        lbl_target = "secondaire" if target == "joystick_2" else "principal"

        i = combo.findData(joy)
        if i < 0:
            combo.addItem(f"{joy}: (joystick)", joy)
            i = combo.count() - 1
        combo.setCurrentIndex(i)
        spin.setValue(button)
        self._capture_status.setText(f"Bouton {lbl_target} détecté : joystick {joy}, bouton {button}.")
        self._end_capture()

    def _cancel_capture(self):
        if self._capture_target is not None:
            self._capture_status.setText("Détection annulée.")
        hotkey.cancel_capture()
        self._end_capture()

    def _end_capture(self):
        self._capture_timeout.stop()
        self._capture_target = None
        if self._fallback_listener is not None:
            self._fallback_listener.stop()
            self._fallback_listener = None
        for cap in (self._key_edit, self._cap_key_edit):
            cap.setCapturing(False)
        for b in (self._key_edit, self._cap_key_edit, self._joy_capture_btn, self._joy_capture_btn_2):
            b.setEnabled(True)
        self._joy_capture_btn.setText("Détecter")
        self._joy_capture_btn_2.setText("Détecter")
        self._refresh_state()

    # ── Tests voix / micro ───────────────────────────────────────────────────
    def _test_tts(self):
        from core import voice
        engine = self._tts_combo.currentData()
        saved_engine = config.load().get("tts_engine", "kokoro")
        self._tts_test_btn.setEnabled(False)
        self._tts_result.setText("Lecture en cours…")

        def run():
            try:
                if voice.is_muted():
                    self._tts_done.emit("Voix coupée (bouton 🔇 de l'overlay).")
                    return
                voice.set_tts_engine(engine)
                asyncio.run(voice.speak("Test de la voix d'ARIA. Tous les systèmes sont nominaux.",
                                        source="test-parametres"))
                self._tts_done.emit(f"✓ Moteur réellement utilisé : {voice._last_tts_used}")
            except Exception as e:
                self._tts_done.emit(f"Erreur : {type(e).__name__}: {e}")
            finally:
                voice.set_tts_engine(saved_engine)   # le choix n'est pris qu'a Enregistrer

        threading.Thread(target=run, daemon=True, name="settings-tts-test").start()

    def _on_tts_done(self, text: str):
        self._tts_result.setText(text)
        self._tts_test_btn.setEnabled(True)

    def _test_mic(self):
        from core import voice
        self._mic_btn.setEnabled(False)
        self._mic_btn.setText("●  Parle…")
        self._mic_result.setText("Parle maintenant (3 s)…")

        def run():
            try:
                stop = threading.Event()
                threading.Timer(3.0, stop.set).start()
                audio = voice.record_audio(stop)
                if audio.size == 0:
                    self._mic_done.emit("Aucun son capté.")
                    return
                dur = len(audio) / 16000
                peak = float(abs(audio).max())
                level = "très faible — micro muet ?" if peak < 0.02 else ("correct" if peak < 0.9 else "saturé")
                text = voice.transcribe(audio)
                self._mic_done.emit(f"{dur:.1f} s · niveau {peak:.2f} ({level})\n"
                                    f"« {text or '(rien / filtré)'} »")
            except Exception as e:
                self._mic_done.emit(f"Erreur : {type(e).__name__}: {e}")

        threading.Thread(target=run, daemon=True, name="settings-mic-test").start()

    def _on_mic_done(self, text: str):
        self._mic_result.setText(text)
        self._mic_btn.setText("●  Enregistrer 3 s")
        self._mic_btn.setEnabled(True)

    def _copy_token(self):
        from PyQt6.QtWidgets import QApplication
        if self._token_edit.text():
            QApplication.clipboard().setText(self._token_edit.text())
            self._token_msg.setText("✓ Jeton copié : colle-le dans la propriété « Jeton » du widget iCUE.")

    def _regenerate_token(self):
        """Action immediate : nouveau jeton, applique a chaud au pont en marche.
        L'ancien jeton cesse de fonctionner (le widget devra etre mis a jour)."""
        from core import xeneon_bridge
        token = xeneon_bridge.new_token()
        cfg = config.load()
        cfg["xeneon_bridge_token"] = token
        config.save(cfg)
        xeneon_bridge.set_token(token)
        self._token_edit.setText(token)
        self._token_msg.setText("Nouveau jeton actif : recopie-le dans le widget iCUE (l'ancien ne marche plus).")

    def _choose_starhead_tools(self):
        dlg = StarHeadToolsDialog(self._starhead_tools, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._starhead_tools = dlg.selected()
            self._refresh_starhead_tools_label()
            self._refresh_state()

    def _refresh_starhead_tools_label(self):
        from core import starhead
        n, total = len(self._starhead_tools), len(starhead.CATALOG)
        self._starhead_tools_lbl.setText(f"Outils disponibles — {n} sur {total} activés")
        titles = [t["title"] for t in starhead.CATALOG if t["name"] in self._starhead_tools]
        self._starhead_tools_desc.setText(", ".join(titles) + "." if titles
                                          else "Aucun outil : StarHead ne sera pas utilisé.")

    def _test_starhead(self):
        from core import starhead
        self._starhead_test_btn.setEnabled(False)
        self._starhead_result.setText("Connexion…")

        def run():
            import time as _t
            t0 = _t.perf_counter()
            text = asyncio.run(starhead.call_tool("sc_ship_info", {"ship": "Carrack"}))
            dt = _t.perf_counter() - t0
            if text.startswith("StarHead indisponible"):
                self._starhead_done.emit(f"✕ {text.split('.')[0]}.")
            else:
                self._starhead_done.emit(f"✓ Réponse en {dt:.1f} s.")

        threading.Thread(target=run, daemon=True, name="settings-starhead-test").start()

    def _on_starhead_done(self, text: str):
        self._starhead_result.setText(text)
        self._starhead_test_btn.setEnabled(True)

    # ── Télémétrie ───────────────────────────────────────────────────────────
    def _toggle_passphrase(self, shown: bool):
        self._passphrase_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password)
        self._passphrase_show.setText("Masquer" if shown else "Afficher")

    def _refresh_telemetry_status(self):
        status = telemetry.get_status()
        ok, short = _STATUS_CHIPS.get(status["state"], (None, "Inconnu"))
        _set_chip(self._telemetry_chip, ok, short)
        self._telemetry_status.setText(status["message"])
        self._sync_panel_toggle()

    def _sync_panel_toggle(self):
        """Le panneau peut être fermé par son propre bouton."""
        overlay = self.parent()
        if not hasattr(overlay, "telemetry_panel_visible"):
            return
        self._panel_chk.blockSignals(True)
        self._panel_chk.setChecked(bool(overlay.telemetry_panel_visible()))
        self._panel_chk.blockSignals(False)
        self._panel_chk.update()

    def _toggle_telemetry_panel(self, on: bool):
        overlay = self.parent()
        if hasattr(overlay, "set_telemetry_panel"):
            overlay.set_telemetry_panel(on)

    def _test_telemetry(self):
        values = self._collect()
        phrase = values["telemetry_passphrase"]
        problems = settings_model.problems({**values, "xeneon_bridge_enabled": False})
        if any(p.startswith("Phrase de passe") for p in problems):
            self._telemetry_result.setText("✕ Phrase de passe : caractère non pris en charge.")
            return
        port = values["telemetry_port"]
        self._telemetry_test_btn.setEnabled(False)
        self._telemetry_result.setText("Essai en cours…")

        def run():
            self._telemetry_done.emit(*settings_api.run_telemetry_test(port, phrase))

        threading.Thread(target=run, daemon=True, name="settings-telemetry-test").start()

    def _on_telemetry_done(self, ok: bool, message: str):
        self._telemetry_result.setText(("✓ " if ok else "✕ ") + message)
        self._telemetry_test_btn.setEnabled(True)

    # ── Actions / sous-dialogs ───────────────────────────────────────────────
    def _refresh_bindings_label(self):
        from core.sc_bindings import load_bindings, load_keywords
        n_b, n_k = len(load_bindings()), len(load_keywords())
        self._bindings_lbl.setText(f"{n_b} actions importées, {n_k} mots-clés configurés."
                                   if n_b else "Aucun fichier de bindings importé.")

    def _refresh_profile_label(self):
        from core import profile as _pilot_profile
        p = _pilot_profile.load()
        self._profile_lbl.setText(
            f"Vaisseau : {p.get('main_ship') or '—'} · Base : {p.get('home_base') or '—'} · "
            f"{len(p.get('notes', []))} note(s)")

    def _refresh_cost(self):
        stats = get_stats()
        sources = stats.get("sources", {})
        rows = sorted(sources.items(), key=lambda kv: kv[1].get("cost_usd", 0), reverse=True)
        total = stats["cost_usd"] or 0.0          # Claude seul (base des % de la repartition)
        groq = stats.get("groq") or {}
        g_cost = groq.get("cost_usd", 0.0)
        grand = stats.get("total_usd", total + g_cost)
        self._kpi["total"].setText(f"{_money(grand)} $")
        self._kpi_sub["total"].setText(f"≈ {_money(grand * _EUR_PER_USD)} € (indicatif)")
        self._kpi["claude"].setText(f"{_money(total)} $")
        self._kpi_sub["claude"].setText(
            f"1er poste : {_SOURCE_LABELS.get(rows[0][0], rows[0][0])}" if rows else "Aucun appel")
        self._kpi["groq"].setText(f"{_money(g_cost)} $")
        self._kpi_sub["groq"].setText(f"{_int(groq.get('calls', 0))} transcriptions")
        a_min = groq.get("audio_seconds", 0.0) / 60
        b_min = groq.get("billed_seconds", 0.0) / 60
        self._groq_calls.setText(_int(groq.get("calls", 0)))
        self._groq_audio.setText(f"{a_min:.1f} min".replace(".", ","))
        self._groq_billed.setText(f"{b_min:.1f}".replace(".", ",") + f" min · {_money(g_cost)} $")

        # Reconstruit la carte de repartition
        lay = self._cost_card._lay
        while lay.count():
            item = lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._cost_card._n = 0
        self._cost_items = []
        for name, s in rows:
            cost = s.get("cost_usd", 0.0)
            share = cost / total * 100 if total else 0
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(0, 12, 0, 12)
            v.setSpacing(6)
            head = QHBoxLayout()
            title = _label(_SOURCE_LABELS.get(name, name), "rowTitle")
            price = _label(f"{_money(cost)} $  ·  {share:.0f} %", "rowTitle")
            head.addWidget(title)
            head.addStretch()
            head.addWidget(price)
            v.addLayout(head)
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setValue(int(share * 10))
            bar.setTextVisible(False)
            v.addWidget(bar)
            details = []
            if "calls" in s:
                details.append(f"{_int(s['calls'])} appels")
            details.append(f"{_int(s.get('input_tokens', 0))} tokens en entrée")
            details.append(f"{_int(s.get('output_tokens', 0))} en sortie")
            if s.get("cache_read_tokens") or s.get("cache_write_tokens"):
                details.append(f"cache {_int(s.get('cache_read_tokens', 0))} lus / "
                               f"{_int(s.get('cache_write_tokens', 0))} écrits")
            v.addWidget(_label(" · ".join(details), "rowDesc"))
            self._cost_card.add(w)
            self._cost_items.append((title, price))
        if not rows:
            self._cost_card.add(_label("Aucune consommation enregistrée.", "rowDesc"))

        tarifs = " · ".join(f"{m.replace('claude-', '')} {i:g} $ / {o:g} $"
                            for m, (i, o) in usage_prices().items())
        since = stats.get("since")
        self._cost_since.setText(
            (f"Comptage depuis le {since}. " if since else "")
            + f"Claude, par million de tokens (entrée / sortie) : {tarifs}. Cache : lecture 0,1×, "
            "écriture 1,25× ; Batch −50 %. Groq : "
            + " · ".join(f"{m} {p:g} $/h d'audio" for m, p in groq_prices().items())
            + f", minimum {GROQ_MIN_BILLED_S:g} s par transcription. Estimations ARIA — factures "
            "réelles sur console.anthropic.com et console.groq.com. Groq est compté depuis le "
            "2026-09-23.")

    def _reset_cost(self):
        ok = QMessageBox.question(
            self, "Remettre à zéro",
            "Effacer tout l'historique de coût (Claude et Groq) ?\nCette action est irréversible.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ok == QMessageBox.StandardButton.Yes:
            reset_usage()
            self._refresh_cost()

    def _open_profile(self):
        from ui.profile_dialog import ProfileDialog
        ProfileDialog(self).exec()
        self._refresh_profile_label()

    def _open_bindings(self):
        from ui.bindings_dialog import BindingsDialog
        BindingsDialog(self).exec()
        self._refresh_bindings_label()

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier des captures", self._ss_edit.text())
        if folder:
            self._ss_edit.setText(folder)

    def _browse_gamelog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Game.log", self._gamelog_edit.text(),
                                              "Game.log (Game.log);;Logs (*.log)")
        if path:
            self._gamelog_edit.setText(path)

    # ── Enregistrer / fermer ─────────────────────────────────────────────────
    def _save(self):
        values = self._collect()
        if self._problems(values):
            return
        keys = self._typed_keys()
        if keys:
            try:
                api_keys.save(keys)
            except (ValueError, OSError) as e:
                self._key_note.setText(f"Rien n'a été enregistré. {e}")
                self.show_page("IA et clés")
                return
        cfg = settings_model.merge_into_config(config.load(), values)
        config.save(cfg)
        self._initial = values
        if self._on_save:
            self._on_save(cfg)
        self._refresh_state()
        self.accept()

    def showEvent(self, e):
        super().showEvent(e)
        self._refresh_telemetry_status()
        self._status_timer.start()

    def done(self, result):
        self._status_timer.stop()
        # accept/reject/croix : ne jamais laisser une capture en attente dans hotkey
        self._capture_timeout.stop()
        hotkey.cancel_capture()
        if self._fallback_listener is not None:
            self._fallback_listener.stop()
            self._fallback_listener = None
        super().done(result)
