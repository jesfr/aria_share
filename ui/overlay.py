import asyncio
import contextlib
import time
import threading
import ctypes
import ctypes.wintypes
import math
from PyQt6.QtWidgets import (
    QApplication, QWidget, QPushButton, QSystemTrayIcon, QMenu, QLabel, QMessageBox,
    QFrame, QHBoxLayout, QVBoxLayout
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QRect, QTimer
from PyQt6.QtGui import QFont, QPainter, QColor, QPen, QBrush, QCursor, QIcon, QPixmap, QRadialGradient

# Win32: force la fenêtre au niveau HWND_TOPMOST même sous un jeu DirectX fullscreen
_user32 = ctypes.windll.user32
_HWND_TOPMOST  = -1
_SWP_NOMOVE    = 0x0002
_SWP_NOSIZE    = 0x0001
_SWP_NOACTIVATE = 0x0010

_WDA_EXCLUDEFROMCAPTURE = 0x11

def _force_topmost(hwnd: int):
    _user32.SetWindowPos(hwnd, _HWND_TOPMOST, 0, 0, 0, 0,
                         _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)

from core.voice import record_audio, use_groq_stt, transcribe, transcribe_racing, speak, speak_from_queue, preload_kokoro, set_tts_engine, stop_speaking, beep_start, beep_end, toggle_mute, is_muted
import core.voice as voice
from core.ai import ask
from core.screenshot_watcher import get_last_context, clear_context, start as start_watcher, stop as stop_watcher, analyze as analyze_screenshot
from core import gamelog_watcher
from core import hotkey, config
from core import telemetry, tts_queue, xeneon_bridge, self_destruct
from ui.settings_dialog import SettingsDialog
from ui.chat_panel import ChatPanel
from ui.telemetry_panel import TelemetryPanel


_INJURY_PARTS = {"head": "à la tête", "torso": "au torse", "left arm": "au bras gauche",
                 "right arm": "au bras droit", "left leg": "à la jambe gauche",
                 "right leg": "à la jambe droite"}
_INJURY_SEVERITY = {"minor": "légère", "moderate": "modérée", "severe": "grave"}

_FLIGHT_MODE_BADGES = {
    "scm":      ("SCM",      QColor(255, 80, 80),   QColor(255, 80, 80, 40),   QColor(255, 80, 80, 140)),
    "nav":      ("NAV",      QColor(0, 200, 255),   QColor(0, 200, 255, 40),   QColor(0, 200, 255, 140)),
    "furtif":   ("FURTIF",   QColor(150, 170, 255), QColor(120, 140, 255, 40), QColor(150, 170, 255, 140)),
    "quantum":  ("QUANTUM",  QColor(180, 120, 255), QColor(180, 120, 255, 40), QColor(180, 120, 255, 140)),
    "vaisseau": ("VOL",      QColor(0, 230, 180),   QColor(0, 230, 180, 40),   QColor(0, 230, 180, 140)),
    "sol":      ("AU SOL",   QColor(133, 224, 166), QColor(80, 180, 120, 40),  QColor(80, 180, 120, 140)),
    "inconnu":  ("HORS JEU", QColor(154, 176, 186), QColor(90, 110, 120, 40),  QColor(90, 110, 120, 140)),
}


@contextlib.contextmanager
def _hidden_from_capture():
    """Retire les fenêtres d'ARIA de la capture d'écran le temps du « grab » :
    l'image part chez Claude et ne doit contenir aucune donnée de télémétrie."""
    handles = [int(w.winId()) for w in QApplication.topLevelWidgets() if w.isVisible()]
    for h in handles:
        _user32.SetWindowDisplayAffinity(h, _WDA_EXCLUDEFROMCAPTURE)
    try:
        if handles:
            time.sleep(0.05)   # laisse le compositeur appliquer l'exclusion
        yield
    finally:
        for h in handles:
            _user32.SetWindowDisplayAffinity(h, 0)


def _gamelog_announcement(event: str, data: dict):
    """(phrase, gravite) a annoncer pour un evenement du Game.log, ou None.
    Pas d'annonce pour ce que le joueur voit deja clairement (destruction,
    contrat accepte, recompense) -- seulement ce qui demande une action."""
    if event == "downed":
        return ("Tu es à terre, les secours arrivent.", "critical")
    if event == "injury":
        words = ["Blessure",
                 _INJURY_SEVERITY.get((data.get("severity") or "").lower(), ""),
                 _INJURY_PARTS.get((data.get("part") or "").lower(), "")]
        return (" ".join(w for w in words if w) + f", soin niveau {data.get('tier')} requis.",
                "warning")
    if event == "fined":
        return (f"Amende de {data.get('amount')} UEC.", "info")
    if event == "contract_failed":
        return ("Contrat échoué.", "warning")
    if event == "contract_complete":
        return ("Contrat terminé.", "info")
    return None


class WorkerThread(QThread):
    result_ready = pyqtSignal(str, str)
    status = pyqtSignal(str)

    def __init__(self, history: list, stop_event, preset_text: str = ""):
        super().__init__()
        self.history = history
        self.stop_event = stop_event
        self.preset_text = preset_text

    def run(self):
        import time
        from core.logger import log as _log
        _log = _log("worker")

        try:
            if self.preset_text:
                user_text = self.preset_text
                self.status.emit(f"Commande: {user_text[:50]}")
            else:
                self.status.emit("Ecoute...")
                audio = record_audio(self.stop_event)

                t0 = time.time()
                self.status.emit("Transcription...")
                if config.load().get("local_whisper_prefilter"):
                    user_text = asyncio.run(transcribe_racing(audio))
                else:
                    user_text = transcribe(audio)
                if not user_text:
                    self.status.emit("Pret")
                    return
                self.status.emit(f"[{time.time()-t0:.1f}s] {user_text[:50]}")

            # Question sur l'etat du vaisseau : repondue ici, sans IA en ligne
            # (les donnees du jeu restent sur le PC) et hors de l'historique.
            local = telemetry.try_answer(user_text)
            if local:
                self.status.emit("Réponse locale — Pret")
                self.result_ready.emit(user_text, local)
                asyncio.run(speak(local, source="telemetrie", local_only=True))
                return

            t1 = time.time()
            sc_ctx = get_last_context()

            # Pipeline streaming : ask() produit des phrases → speak_from_queue les lit
            async def _pipeline():
                q = asyncio.Queue()
                speak_task = asyncio.create_task(speak_from_queue(q))
                r = await ask(user_text, self.history, extra_context=sc_ctx,
                              sentence_queue=q)
                await speak_task
                return r

            try:
                reply = asyncio.run(_pipeline())
            except Exception as pipe_err:
                _log.error(f"Pipeline stream erreur: {pipe_err}", exc_info=True)
                reply = asyncio.run(ask(user_text, self.history, extra_context=sc_ctx))
                try:
                    asyncio.run(speak(reply, source="reponse-fallback"))
                except Exception as tts_err:
                    _log.error(f"TTS fallback erreur: {tts_err}", exc_info=True)

            if not reply:
                self.status.emit("Pret")
                return
            from core.voice import _last_tts_used
            self.status.emit(f"IA+TTS [{time.time()-t1:.1f}s] ({_last_tts_used}) — Pret")
            self.result_ready.emit(user_text, reply)

        except Exception as e:
            _log.error(f"WorkerThread crash: {type(e).__name__}: {e}", exc_info=True)
            self.status.emit(f"Erreur: {type(e).__name__} — voir aria.log")



class OverlayWindow(QWidget):
    # Signals for thread-safe UI updates from hotkey/watcher threads
    _trigger_signal  = pyqtSignal()
    _release_signal  = pyqtSignal()
    _watcher_signal  = pyqtSignal(str, str)
    _capture_signal  = pyqtSignal()
    _death_signal    = pyqtSignal(str)   # killer handle -> RSI lookup + TTS
    _telemetry_signal = pyqtSignal(str, object)  # (event, data) depuis le thread gRPC
    _bridge_toggle_overlay_signal = pyqtSignal()  # pont Xeneon Edge -> thread Qt (session AP)
    _bridge_apply_settings_signal = pyqtSignal(object)  # Parametres modifies depuis le Xeneon (session AS)
    _bridge_panel_signal = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.history = []
        self._worker = None
        self._status_text = "ARIA — Chargement..."
        self._response_text = ""
        self._listening = False
        self._drag_pos = None
        self._cfg = config.load()
        self._font_size = self._cfg.get("font_size", 8)
        self._pulse_phase = 0.0
        self._last_hud_alert: dict | None = None  # session AP : consomme par le pont Xeneon Edge
        self._overlay_visible = False  # miroir thread-safe de isVisible() -- QWidget n'est pas thread-safe,
                                        # lu depuis le thread HTTP du pont Xeneon Edge (voir showEvent/hideEvent)

        self._trigger_signal.connect(self._start_recording)
        self._release_signal.connect(self._stop_recording)
        self._watcher_signal.connect(self._on_watcher_event)
        self._capture_signal.connect(self._on_capture_hotkey)
        self._death_signal.connect(self._on_death_notification)
        self._telemetry_signal.connect(self._on_telemetry_event)
        self._bridge_toggle_overlay_signal.connect(self._toggle_overlay_visibility)
        self._bridge_apply_settings_signal.connect(self._apply_settings)
        self._bridge_panel_signal.connect(self.set_telemetry_panel)
        # Miroirs lus depuis le thread HTTP du pont (jamais d'appel QWidget hors thread Qt)
        self._settings_dialog_open = False
        self._panel_visible = False
        self._stop_event = None
        self._last_killer = ""
        self._telemetry_panel: TelemetryPanel | None = None
        self._last_flight_mode: str | None = None

        self._init_ui()
        self._start_services()
        preload_kokoro()
        if self._cfg.get("local_whisper_prefilter") or not use_groq_stt():
            from core.voice import preload_local_whisper
            preload_local_whisper()
        if self._cfg.get("xeneon_bridge_enabled"):
            self._start_xeneon_bridge()

    @staticmethod
    def _make_icon(size=64) -> QIcon:
        px = QPixmap(size, size)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Fond cercle sombre
        p.setBrush(QBrush(QColor(8, 18, 32)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(1, 1, size - 2, size - 2)

        # Anneau cyan extérieur
        pen = QPen(QColor(0, 200, 255), max(2, size // 20))
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        m = size // 10
        p.drawEllipse(m, m, size - 2 * m, size - 2 * m)

        # Anneau intérieur fin
        pen2 = QPen(QColor(0, 150, 200, 120), max(1, size // 32))
        p.setPen(pen2)
        m2 = size // 5
        p.drawEllipse(m2, m2, size - 2 * m2, size - 2 * m2)

        # Texte "A" central
        f = QFont("Consolas", size // 3, QFont.Weight.Bold)
        p.setFont(f)
        p.setPen(QPen(QColor(0, 220, 255)))
        p.drawText(px.rect(), Qt.AlignmentFlag.AlignCenter, "A")

        # 3 petits points orbitaux
        dot_r = max(2, size // 20)
        dot_color = QColor(0, 200, 255, 200)
        p.setBrush(QBrush(dot_color))
        p.setPen(Qt.PenStyle.NoPen)
        cx, cy, r = size // 2, size // 2, size * 38 // 100
        import math
        for angle in (0, 120, 240):
            rad = math.radians(angle)
            dx = int(cx + r * math.cos(rad))
            dy = int(cy + r * math.sin(rad))
            p.drawEllipse(dx - dot_r, dy - dot_r, dot_r * 2, dot_r * 2)

        p.end()
        return QIcon(px)

    def _init_ui(self):
        self.setWindowTitle("ARIA Share")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowOpacity(0.93)
        self.setFixedWidth(508)
        self.setMinimumHeight(74)
        self.setMaximumHeight(500)
        self.resize(508, 74)
        self.setStyleSheet("background: #08121f; border: 1px solid #00c8ff; border-radius: 8px;")

        btn_style = """
            QPushButton { background: transparent; border: none; color: #00c8ff88; font-size: 14px; }
            QPushButton:hover { color: #00c8ff; }
        """
        # Mute button 🔊/🔇
        self._mute_btn = QPushButton("🔊", self)
        self._mute_btn.setGeometry(394, 10, 24, 24)
        self._mute_btn.setStyleSheet(btn_style)
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._mute_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._mute_btn.setToolTip("Couper la voix d'ARIA")

        # Bilan button 📊
        self._bilan_btn = QPushButton("📊", self)
        self._bilan_btn.setGeometry(422, 10, 24, 24)
        self._bilan_btn.setStyleSheet(btn_style)
        self._bilan_btn.clicked.connect(self._on_bilan_click)
        self._bilan_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._bilan_btn.setToolTip("Bilan de session")

        # Chat button 💬
        self._chat_btn = QPushButton("💬", self)
        self._chat_btn.setGeometry(450, 10, 24, 24)
        self._chat_btn.setStyleSheet(btn_style)
        self._chat_btn.clicked.connect(self._toggle_chat)
        self._chat_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        # Settings button ⚙
        self._settings_btn = QPushButton("⚙", self)
        self._settings_btn.setGeometry(478, 10, 24, 24)
        self._settings_btn.setStyleSheet(btn_style)
        self._settings_btn.clicked.connect(self._open_settings)
        self._settings_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

        # Badge du mode de vol (indicateur : le mode vient du jeu)
        self._flight_mode_btn = QPushButton(self)
        self._flight_mode_btn.setGeometry(286, 10, 78, 24)
        self._flight_mode_btn.setToolTip("Mode de vol (télémétrie du jeu)")
        self._update_flight_mode_btn()

        # Chat panel (partagé avec le même historique)
        self._chat_panel = ChatPanel(self.history)

        # Icône system tray
        icon = self._make_icon(64)
        self.setWindowIcon(icon)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip("ARIA Share — Co-pilote Star Citizen")
        tray_menu = QMenu()
        tray_menu.setStyleSheet("""
            QMenu { background: #08121f; color: #c8dce8; border: 1px solid #00c8ff44;
                    font-family: Consolas; font-size: 9pt; }
            QMenu::item:selected { background: #0d3a55; }
        """)
        act_show   = tray_menu.addAction("Afficher ARIA")
        act_chat   = tray_menu.addAction("Chat")
        tray_menu.addSeparator()
        self._act_xeneon = tray_menu.addAction("Xeneon Edge (dashboard compagnon)")
        self._act_xeneon.setCheckable(True)
        self._act_xeneon.setChecked(self._cfg.get("xeneon_bridge_enabled", False))
        self._act_xeneon.toggled.connect(self._on_xeneon_toggled)
        tray_menu.addSeparator()
        act_quit   = tray_menu.addAction("Quitter")
        act_show.triggered.connect(self._show_overlay)
        act_chat.triggered.connect(self._toggle_chat)
        act_quit.triggered.connect(QApplication.quit)
        self._tray.setContextMenu(tray_menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

        # Position milieu-gauche
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.left() + 20, screen.top() + (screen.height() - 74) // 2)

        # Zone de réponse (QLabel enfant, fond transparent)
        self._response_label = QLabel("", self)
        self._response_label.setWordWrap(True)
        self._response_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._response_label.setFont(QFont("Consolas", self._font_size))
        self._response_label.setStyleSheet(
            "background: transparent; color: #dce8f0; border: none; padding: 0;"
        )
        self._response_label.setGeometry(14, 48, self.width() - 28, 0)

        # Pulse animation pendant l'écoute
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(80)
        self._pulse_timer.timeout.connect(self._update_pulse)

        # Auto-effacement de la réponse
        self._fade_timer = QTimer(self)
        self._fade_timer.setSingleShot(True)
        self._fade_timer.timeout.connect(self._on_fade_timeout)

        # Bannière d'urgence auto-destruction
        self._sd_active = False
        self._sd_detonated = False
        self._sd_danger = None   # None = jamais encore evalue (force le 1er setStyleSheet)
        self._sd_count_text = None
        self._sd_frame = QFrame(self)
        self._sd_frame.setGeometry(12, 48, self.width() - 24, 56)
        self._sd_frame.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(90, 10, 20, 245), stop:1 rgba(40, 5, 12, 245));
                border: 1.5px solid #ff3344;
                border-radius: 6px;
            }
        """)
        sd_lay = QHBoxLayout(self._sd_frame)
        sd_lay.setContentsMargins(10, 4, 10, 4)
        sd_lay.setSpacing(10)

        sd_text_vbox = QVBoxLayout()
        sd_text_vbox.setSpacing(1)
        self._sd_title_lbl = QLabel("🚨 AUTO-DESTRUCTION 🚨", self._sd_frame)
        self._sd_title_lbl.setStyleSheet("color: #ffdddd; font-family: Consolas; font-weight: bold; font-size: 8.5pt; border: none; background: transparent;")
        self._sd_sub_lbl = QLabel("ÉVACUEZ LE VAISSEAU", self._sd_frame)
        self._sd_sub_lbl.setStyleSheet("color: #ff99aa; font-family: Consolas; font-size: 7.5pt; border: none; background: transparent;")
        sd_text_vbox.addWidget(self._sd_title_lbl)
        sd_text_vbox.addWidget(self._sd_sub_lbl)
        sd_lay.addLayout(sd_text_vbox, 1)

        self._sd_count_lbl = QLabel("T- 20s", self._sd_frame)
        self._sd_count_lbl.setStyleSheet("color: #ffffff; font-family: Consolas; font-weight: 900; font-size: 13pt; border: none; background: transparent;")
        sd_lay.addWidget(self._sd_count_lbl)

        self._sd_cancel_btn = QPushButton("Annuler", self._sd_frame)
        self._sd_cancel_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._sd_cancel_btn.setStyleSheet("""
            QPushButton {
                background: rgba(255, 255, 255, 0.15);
                border: 1px solid #ff6677;
                border-radius: 4px;
                color: #ffffff;
                font-family: Consolas;
                font-size: 8pt;
                font-weight: bold;
                padding: 4px 8px;
            }
            QPushButton:hover {
                background: rgba(255, 50, 70, 0.6);
            }
        """)
        self._sd_cancel_btn.clicked.connect(self._on_cancel_self_destruct)
        sd_lay.addWidget(self._sd_cancel_btn)
        self._sd_frame.hide()

        self._sd_timer = QTimer(self)
        self._sd_timer.setInterval(100)
        self._sd_timer.timeout.connect(self._update_self_destruct)
        self._sd_timer.start()

        # Timer pour maintenir TOPMOST même quand SC prend le focus
        self._topmost_timer = QTimer(self)
        self._topmost_timer.timeout.connect(self._refresh_topmost)
        self._topmost_timer.start(2000)

    def _refresh_topmost(self):
        if self.isVisible():
            hwnd = int(self.winId())
            _force_topmost(hwnd)
            self.update()  # rafraîchit le point vert apprentissage

    def _on_cancel_self_destruct(self):
        self_destruct.cancel()
        self._update_self_destruct()

    def _update_self_destruct(self):
        status = self_destruct.get_status()
        active = status.get("active", False)
        if active != self._sd_active:
            self._sd_active = active
            if active:
                # Reset : une nouvelle autodestruction doit repartir d'un etat
                # propre, pas des valeurs en cache (detonated/danger/texte) de
                # la precedente, sinon le 1er tick de la nouvelle serait
                # faussement "inchange" et sauterait son propre rendu initial.
                self._sd_detonated = False
                self._sd_danger = None
                self._sd_count_text = None
                self._sd_frame.show()
                # Titre adapté au vaisseau
                ship = status.get("ship") or "VAISSEAU"
                self._sd_sub_lbl.setText(f"ÉVACUEZ LE {ship.upper()}")
                self._sd_title_lbl.setText("🚨 AUTO-DESTRUCTION 🚨")
                self._sd_cancel_btn.show()
            else:
                self._sd_frame.hide()
            self._resize_to_content()
            self.update()

        if active:
            detonated = status.get("detonated", False)
            # setText/setStyleSheet ne sont reappliques que sur un changement
            # reel -- le QTimer tique a 100ms (10 Hz) pendant jusqu'a 20s+,
            # repeter ces appels sans raison a chaque tick est une charge Qt
            # (reparsing/repolish de style) evitable sans aucune perte visuelle.
            if detonated != self._sd_detonated:
                self._sd_detonated = detonated
                # Réutilise le glyphe 🚨 (déjà chargé/rendu sans souci à la
                # construction du widget) plutôt qu'un nouvel emoji jamais
                # rendu jusque-là (💥) : évite une résolution de police à froid
                # pile au moment de plus forte charge (voix + bridge Xeneon +
                # gamelog), point sensible connu du couple Qt6/polices custom
                # sur cette machine (cf. CLAUDE.md, crash STATUS_STACK_BUFFER_OVERRUN).
                if detonated:
                    self._sd_title_lbl.setText("🚨 DÉTONATION 🚨")
                    self._sd_sub_lbl.setText("SIGNAL DU VAISSEAU PERDU")
                    self._sd_count_lbl.setText("0.0s")
                    self._sd_count_text = "0.0s"
                    self._sd_count_lbl.setStyleSheet("color: #ff2233; font-family: Consolas; font-weight: 900; font-size: 13pt; border: none; background: transparent;")
                    self._sd_danger = None
                    self._sd_cancel_btn.hide()
                else:
                    self._sd_title_lbl.setText("🚨 AUTO-DESTRUCTION 🚨")
                    self._sd_cancel_btn.show()

            if not detonated:
                rem = status.get("remaining", 0.0)
                count_text = f"T- {rem:.1f}s"
                if count_text != self._sd_count_text:
                    self._sd_count_text = count_text
                    self._sd_count_lbl.setText(count_text)
                danger = rem <= 5.0
                if danger != self._sd_danger:
                    self._sd_danger = danger
                    color = "#ff3344" if danger else "#ffffff"
                    self._sd_count_lbl.setStyleSheet(f"color: {color}; font-family: Consolas; font-weight: 900; font-size: 13pt; border: none; background: transparent;")

    def _show_overlay(self):
        self.show()
        self.raise_()
        hwnd = int(self.winId())
        _force_topmost(hwnd)

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.isVisible():
                self.hide()
            else:
                self._show_overlay()

    # -- Pont Xeneon Edge (session AP) -------------------------------------
    def _on_xeneon_toggled(self, checked: bool):
        cfg = config.load()
        cfg["xeneon_bridge_enabled"] = checked
        config.save(cfg)
        self._cfg = cfg
        if checked:
            self._start_xeneon_bridge()
        else:
            xeneon_bridge.stop()

    def _xeneon_token(self) -> str:
        """Jeton du pont (config.json::xeneon_bridge_token), cree au premier besoin."""
        token = config.load().get("xeneon_bridge_token")
        if not token:
            token = xeneon_bridge.new_token()
            cfg = config.load()
            cfg["xeneon_bridge_token"] = token
            config.save(cfg)
            self._cfg["xeneon_bridge_token"] = token
        return token

    def _start_xeneon_bridge(self):
        from core.settings_api import SettingsApi
        port = self._cfg.get("xeneon_bridge_port", xeneon_bridge.DEFAULT_PORT)
        settings_api = SettingsApi(
            apply_settings=self._bridge_apply_settings_signal.emit,
            pc_dialog_open=lambda: self._settings_dialog_open,
            set_telemetry_panel=self._bridge_panel_signal.emit,
            telemetry_panel_visible=lambda: self._panel_visible,
        )
        try:
            xeneon_bridge.start(
                state_provider=self._xeneon_status,
                action_handler=self._xeneon_action,
                port=port,
                token=self._xeneon_token(),
                api_handler=settings_api.handle,
            )
        except OSError as e:
            from core.logger import log as _log
            _log("overlay").error(f"Pont Xeneon Edge : port {port} indisponible ({e})")

    def _toggle_overlay_visibility(self):
        """Appele via signal Qt depuis le thread HTTP du pont -- jamais direct."""
        if self._overlay_visible:
            self.hide()
        else:
            self._show_overlay()

    def showEvent(self, event):
        super().showEvent(event)
        self._overlay_visible = True

    def hideEvent(self, event):
        super().hideEvent(event)
        self._overlay_visible = False

    def _xeneon_status(self) -> dict:
        """Appele depuis le thread HTTP du pont -- lecture seule, aucun etat Qt modifie.
        N'accede a AUCUNE API QWidget directement (isVisible() etc.) : QWidget n'est pas
        thread-safe et ce code tourne sur un thread ThreadingHTTPServer, pas le thread Qt --
        utilise les miroirs Python simples (_overlay_visible, _listening, _response_text)
        mis a jour uniquement depuis le thread Qt."""
        alert = self._last_hud_alert
        from core import gamelog_watcher
        p_state = gamelog_watcher.get_player_state()
        return {
            "aria": {
                "listening": self._listening,
                "speaking": bool(voice.is_speaking),
                "last_response": self._response_text,
                "muted": is_muted(),
                "overlay_visible": self._overlay_visible,
            },
            "self_destruct": self_destruct.get_status(),
            "flight_mode": telemetry.flight_mode(),
            "in_ship": p_state.get("in_ship", False),
            "in_quantum": p_state.get("in_quantum", False),
            "ship": (telemetry.current_vehicle() or p_state.get("ship_display_name")
                     or p_state.get("current_ship") or ""),
            "hud_zones": telemetry.hud_zones(),
            "last_alert": alert,
            "active_alert_zones": telemetry.get_active_alert_zones(),
            "telemetry": telemetry.get_status(),
        }

    def _update_flight_mode_btn(self):
        mode = telemetry.flight_mode()
        label, fg_col, bg_col, border_col = _FLIGHT_MODE_BADGES.get(mode, _FLIGHT_MODE_BADGES["inconnu"])
        bg_rgba = f"rgba({bg_col.red()}, {bg_col.green()}, {bg_col.blue()}, {bg_col.alpha() / 255.0:.2f})"
        self._flight_mode_btn.setText(label)
        self._flight_mode_btn.setStyleSheet(f"""
            QPushButton {{
                background: {bg_rgba};
                color: {fg_col.name()};
                border: 1px solid {border_col.name()};
                border-radius: 4px;
                font-family: Consolas;
                font-size: 8pt;
                font-weight: bold;
                padding: 2px 4px;
            }}
        """)

    def _xeneon_action(self, action: str) -> dict:
        """Appele depuis le thread HTTP du pont -- doit rester non-bloquant."""
        if action == "cancel_self_destruct":
            self_destruct.cancel()
            return {"ok": True}
        if action == "start_self_destruct":
            self_destruct.start()
            return {"ok": True}
        if action == "toggle_overlay":
            self._bridge_toggle_overlay_signal.emit()
            return {"ok": True}
        if action == "toggle_mute":
            muted = toggle_mute()
            return {"ok": True, "muted": muted}
        if action.startswith("energy/"):
            # Le pont sert chaque requête dans son propre fil : un appui long peut y attendre
            from core import energy
            system, _, op = action[len("energy/"):].partition("/")
            return energy.apply(system, op)
        if action.startswith("trigger/"):
            action_name = action[len("trigger/"):]
            from core import sc_bindings
            success = sc_bindings.trigger_action(action_name)
            return {"ok": success, "action": action_name}
        if action.startswith("press/"):
            key = action[len("press/"):]
            from core import sc_bindings
            success = sc_bindings._press_direct(key)
            return {"ok": success, "key": key}
        return {"ok": False, "error": f"action inconnue: {action}"}

    def _start_services(self):
        self._start_screenshot_watcher()
        self._start_gamelog()
        self._start_hotkeys()
        self._apply_tts_engine()
        self._start_telemetry()
        self._status_text = "ARIA — Pret"
        self.update()

    def _start_screenshot_watcher(self):
        # Une seule event loop pour toute la vie de l'app (avant : une nouvelle
        # loop + thread a chaque redemarrage des services, jamais arretes)
        if getattr(self, "_ss_loop", None) is None:
            self._ss_loop = asyncio.new_event_loop()
            threading.Thread(target=self._ss_loop.run_forever, daemon=True,
                             name="screenshot-loop").start()
        start_watcher(
            self._cfg["screenshot_folder"],
            self._ss_loop,
            callback=lambda event, data: self._watcher_signal.emit(event, data)
        )

    def _start_gamelog(self):
        def _gamelog_cb(event, data):
            self._watcher_signal.emit(event, data.get("killer") or data.get("victim") or "")
            if event == "death" and data.get("killer"):
                self._death_signal.emit(data["killer"])
            announce = _gamelog_announcement(event, data)
            if announce:
                tts_queue.speak_hud(*announce)   # thread-safe, hors thread Qt

        gamelog_watcher.start(
            self._cfg.get("gamelog_path", "C:\\Program Files\\Roberts Space Industries\\StarCitizen\\LIVE\\Game.log"),
            callback=_gamelog_cb
        )

    def _apply_tts_engine(self):
        set_tts_engine(self._cfg.get("tts_engine", "kokoro"))
        if self._cfg.get("tts_engine", "kokoro") in ("kokoro", "auto"):
            preload_kokoro()   # auto utilise Kokoro hors jeu → précharger aussi

    def _start_telemetry(self):
        telemetry.start(self._cfg, lambda event, data: self._telemetry_signal.emit(event, data))

    def _start_hotkeys(self):
        cfg = self._cfg
        # Global hotkey (voix)
        hotkey.start(
            hotkey=cfg.get("hotkey", "f17"),
            press_callback=lambda: self._trigger_signal.emit(),
            release_callback=lambda: self._release_signal.emit(),
            joystick_binding=cfg.get("joystick_binding"),
            joystick_binding_2=cfg.get("joystick_binding_2"),
        )
        # Hotkey capture d'écran directe
        hotkey.set_capture_hotkey(
            hotkey=cfg.get("capture_hotkey", "f18"),
            callback=lambda: self._capture_signal.emit()
        )

    def _stop_services(self):
        stop_watcher()
        gamelog_watcher.stop()
        hotkey.stop()
        telemetry.stop()

    def _toggle_chat(self):
        if self._chat_panel.isVisible():
            self._chat_panel.hide()
        else:
            # Position juste au-dessus de l'overlay
            geo = self.geometry()
            self._chat_panel.move(geo.left(), geo.top() - 530)
            self._chat_panel.show()
            self._chat_panel.activateWindow()
            self._chat_panel._input.setFocus()

    def ask_for_keys(self):
        """Sans clé pour l'IA, ARIA démarre et ouvre la page où la saisir."""
        self._open_settings(page="IA et clés")

    def welcome(self):
        """Tout premier lancement : les deux réglages à faire, puis les Paramètres."""
        QMessageBox.information(
            self, "Bienvenue dans ARIA Share",
            "Deux réglages et c'est prêt :\n\n"
            "1. Page « Contrôles » : clique sur la case « Parler à ARIA », puis appuie sur la touche "
            "ou le bouton que tu veux utiliser.\n\n"
            "2. Page « IA et clés » : colle ta clé gratuite Groq (bouton « Créer ma clé »). "
            "Sans clé, les commandes vocales et l'état du vaisseau marchent quand même.\n\n"
            "Termine par « Enregistrer ».")
        self._open_settings()

    def _open_settings(self, *_, page: str | None = None):
        dlg = SettingsDialog(self, on_save=self._apply_settings)
        if page:
            dlg.show_page(page)
        self._settings_dialog_open = True     # l'ecran Xeneon ne peut pas enregistrer pendant ce temps
        try:
            dlg.exec()
        finally:
            self._settings_dialog_open = False

    def _toggle_mute(self):
        muted = toggle_mute()
        self._mute_btn.setText("🔇" if muted else "🔊")
        self._mute_btn.setToolTip("Reactiver la voix d'ARIA" if muted else "Couper la voix d'ARIA")

    def _apply_settings(self, cfg: dict):
        """Applique uniquement ce qui a change (avant : arret/redemarrage de
        TOUS les services a chaque Enregistrer, meme pour la taille de police)."""
        old, self._cfg = self._cfg, cfg

        def changed(*keys):
            return any(old.get(k) != cfg.get(k) for k in keys)

        self._font_size = cfg.get("font_size", 8)
        self._response_label.setFont(QFont("Consolas", self._font_size))

        if changed("hotkey", "capture_hotkey", "joystick_binding", "joystick_binding_2"):
            hotkey.stop()
            self._start_hotkeys()
        if changed("screenshot_folder"):
            stop_watcher()
            self._start_screenshot_watcher()
        if changed("gamelog_path"):
            gamelog_watcher.stop()
            self._start_gamelog()
        if changed("tts_engine"):
            self._apply_tts_engine()
        if changed("telemetry_enabled", "telemetry_port", "telemetry_passphrase"):
            telemetry.stop()
            self._last_hud_alert = None
            self._start_telemetry()
            self._refresh_telemetry_view()
        else:
            telemetry.set_thresholds(cfg)
        if (changed("local_whisper_prefilter", "stt_engine")
                and (cfg.get("local_whisper_prefilter") or not use_groq_stt())):
            from core.voice import preload_local_whisper
            preload_local_whisper()
        if changed("xeneon_bridge_enabled", "xeneon_bridge_port", "xeneon_bridge_token"):
            xeneon_bridge.stop()
            if cfg.get("xeneon_bridge_enabled"):
                self._start_xeneon_bridge()
            self._act_xeneon.blockSignals(True)
            self._act_xeneon.setChecked(bool(cfg.get("xeneon_bridge_enabled")))
            self._act_xeneon.blockSignals(False)
        self._resize_to_content()

    def _on_capture_hotkey(self):
        """Hotkey de capture : capture l'écran avec mss → analyse immédiate."""
        from core.logger import log as _mk_log
        _log = _mk_log("capture")
        try:
            import mss
            import mss.tools
            import tempfile
            from pathlib import Path as _Path
            tmp = tempfile.mktemp(suffix="_aria_capture.png")
            with _hidden_from_capture(), mss.MSS() as sct:
                monitor_idx = config.resolve_capture_monitor(sct.monitors)
                monitor = sct.monitors[monitor_idx]
                img = sct.grab(monitor)
                mss.tools.to_png(img.rgb, img.size, output=tmp)
            _log.info(f"Capture: {tmp}")
            self._watcher_signal.emit("analyzing", "capture directe")
            analyze_screenshot(_Path(tmp))
        except Exception as e:
            _log.error(f"Capture erreur: {e}", exc_info=True)
            self._status_text = "ARIA — Erreur capture"
            self.update()

    def _on_death_notification(self, killer: str):
        """Lookup RSI du tueur et annonce TTS. Anti-spam: 1 annonce par mort."""
        if killer == self._last_killer:
            return
        self._last_killer = killer

        def _run():
            from core import rsi_profile
            from core.logger import log as _mk_log
            _log = _mk_log("death_notify")
            try:
                data = rsi_profile.lookup(killer)
                if not data:
                    return  # PNJ ou profil inconnu → pas d'annonce
                summary = rsi_profile.format_for_tts(data)
                handle = data.get("handle") or killer
                text = f"Tué par {handle}. {summary}." if summary else f"Tué par {handle}."
                import asyncio
                asyncio.run(speak(text))
            except Exception as e:
                _log.error(f"Death notify erreur: {e}", exc_info=True)

        threading.Thread(target=_run, daemon=True, name="death-notify").start()

    def set_telemetry_panel(self, visible: bool):
        self._panel_visible = bool(visible)
        if visible:
            if self._telemetry_panel is None:
                self._telemetry_panel = TelemetryPanel()
                self._telemetry_panel.visibility_changed.connect(self._set_panel_mirror)
                self._telemetry_panel.move(20, 100)
            self._telemetry_panel.show()
            self._refresh_telemetry_view()
        elif self._telemetry_panel:
            self._telemetry_panel.hide()

    def _set_panel_mirror(self, visible: bool):
        self._panel_visible = visible   # lu par le pont Xeneon, hors thread Qt

    def telemetry_panel_visible(self) -> bool:
        return bool(self._telemetry_panel and self._telemetry_panel.isVisible())

    def _refresh_telemetry_view(self):
        mode = telemetry.flight_mode()
        if mode != self._last_flight_mode:
            self._last_flight_mode = mode
            self._update_flight_mode_btn()
            self.update()
        if self.telemetry_panel_visible():
            status = telemetry.get_status()
            self._telemetry_panel.update_values(telemetry.hud_zones(), mode,
                                                status.get("message", ""))

    def _on_telemetry_event(self, event: str, data: object):
        if event == "alert":
            phrase, zone = data.get("phrase", ""), data.get("zone", "")
            gravite = data.get("gravite", "warning")
            if not phrase:
                return
            # Voix locale uniquement, texte jamais journalise
            tts_queue.speak_hud(phrase, gravite, local_only=True)
            self._last_hud_alert = {"phrase": phrase, "zone": zone,
                                    "gravite": gravite, "ts": time.time()}
            self._status_text = f"ARIA ⚠ {zone}"
            self._response_text = phrase
            self._response_label.setText(phrase)
            self._resize_to_content()
            self._restart_fade_timer()
            self.update()
        else:
            self._refresh_telemetry_view()

    def _on_watcher_event(self, event: str, data: str):
        _STATUS = {
            "trading_terminal": "ARIA — Terminal trading scanne",
            "equipment_shop":   "ARIA — Magasin scanne",
            "blueprint_shop":   "ARIA — Blueprints scannes",
            "ship_dealer":      "ARIA — Concessionnaire scanne",
            "screenshot_ready": "ARIA — Screenshot pret",
        }
        if event == "analyzing":
            self._status_text = "ARIA — Analyse en cours..."
        elif event in _STATUS:
            self._status_text = _STATUS[event]
            self._response_text = data
            self._response_label.setText(data)
            self._resize_to_content()
            self._restart_fade_timer()
        elif event == "screenshot_error":
            self._status_text = "ARIA — Erreur screenshot"
        self.update()

    def _update_pulse(self):
        self._pulse_phase = (self._pulse_phase + 0.22) % (2 * math.pi)
        self.update()

    def _on_fade_timeout(self):
        self._response_text = ""
        self._response_label.setText("")
        self._resize_to_content()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Fond + bordure
        painter.setBrush(QBrush(QColor(8, 18, 32, 255)))
        if getattr(self, "_sd_active", False):
            painter.setPen(QPen(QColor(255, 50, 70, 220), 2))
        else:
            painter.setPen(QPen(QColor(0, 200, 255, 160), 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)

        # Ligne accent haut
        if getattr(self, "_sd_active", False):
            painter.setPen(QPen(QColor(255, 60, 70, 240), 2))
        else:
            painter.setPen(QPen(QColor(0, 200, 255, 200), 2))
        painter.drawLine(16, 2, self.width() - 16, 2)

        # Point pulsant pendant l'écoute
        text_x = 14
        if self._listening:
            alpha = int(80 + 175 * (1 - math.cos(self._pulse_phase)) / 2)
            painter.setBrush(QBrush(QColor(255, 60, 60, alpha)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(6, 13, 10, 10)
            text_x = 22

        # Texte de statut (s'arrête avant le bouton de mode de vol à x=286)
        text_max_w = 282 - text_x

        # Texte de statut (s'arrête avant le badge ou les boutons)
        if self._listening:
            status_color = QColor(255, 80, 80)
        elif "⚠" in self._status_text:
            status_color = QColor(255, 180, 0)   # orange = alerte HUD
        else:
            status_color = QColor(0, 220, 255)
        painter.setPen(QPen(status_color))
        painter.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        text_rect = QRect(text_x, 5, text_max_w, 34)
        painter.drawText(text_rect,
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter |
                         Qt.TextFlag.TextWordWrap,
                         self._status_text)

        # Séparateur
        painter.setPen(QPen(QColor(0, 200, 255, 60), 1))
        painter.drawLine(14, 42, self.width() - 14, 42)

        # La zone de réponse est rendue par self._response_label (QLabel enfant)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()

    def _on_bilan_click(self):
        self._start_text_command("bilan de session")

    def _start_text_command(self, text: str):
        """Lance un WorkerThread avec un texte prédéfini (sans enregistrement micro)."""
        if self._worker is not None:
            return
        self._listening = True
        self._pulse_timer.start()
        self._worker = WorkerThread(self.history, None, preset_text=text)
        self._worker.status.connect(self._update_status)
        self._worker.result_ready.connect(self._on_result)
        self._worker.finished.connect(self._on_worker_done)
        self._worker.start()

    def _start_recording(self):
        if self._worker is not None:
            # Barge-in : coupe le TTS immédiatement sans démarrer un nouveau worker
            stop_speaking()
            beep_start()
            return
        self._fade_timer.stop()
        if voice.is_speaking:
            stop_speaking()
        beep_start()
        import threading
        self._stop_event = threading.Event()
        self._listening = True
        self._pulse_timer.start()
        self._worker = WorkerThread(self.history, self._stop_event)
        self._worker.status.connect(self._update_status)
        self._worker.result_ready.connect(self._on_result)
        self._worker.finished.connect(self._on_worker_done)
        self._worker.start()

    def _stop_recording(self):
        if self._stop_event:
            self._stop_event.set()
            beep_end()

    def _update_status(self, text: str):
        self._status_text = f"ARIA — {text}"
        self.update()

    def _resize_to_content(self):
        from PyQt6.QtGui import QFontMetrics
        screen = QApplication.primaryScreen()
        screen_h = screen.availableGeometry().height() if screen else 1080
        max_h    = int(screen_h * 0.75)
        old_h    = self.height()
        sd_h     = 62 if getattr(self, "_sd_active", False) else 0
        response_top = 48 + sd_h

        if not self._response_text:
            new_h = 74 + sd_h
        else:
            fm = QFontMetrics(QFont("Consolas", self._font_size))
            text_width = self.width() - 28
            rect = fm.boundingRect(0, 0, text_width, 10000,
                                   int(Qt.TextFlag.TextWordWrap), self._response_text)
            new_h = max(74 + sd_h, min(56 + sd_h + rect.height() + 18, max_h))
        if new_h != old_h:
            # Ancre le bord bas (grandit vers le haut)
            self.move(self.x(), self.y() + old_h - new_h)
            self.resize(self.width(), new_h)
        self._response_label.setGeometry(14, response_top, self.width() - 28, max(0, self.height() - response_top - 4))

    def _restart_fade_timer(self):
        fade_s = self._cfg.get("overlay_fade_seconds", 30)
        if fade_s > 0:
            self._fade_timer.start(fade_s * 1000)

    def _on_result(self, user_text: str, reply: str):
        self._response_text = reply
        self._response_label.setText(reply)
        self._resize_to_content()
        self._restart_fade_timer()
        self.update()

    def _on_worker_done(self):
        self._listening = False
        self._pulse_timer.stop()
        self._pulse_phase = 0.0
        self._worker = None
        self.update()

    def closeEvent(self, event):
        self._stop_services()
        event.accept()
