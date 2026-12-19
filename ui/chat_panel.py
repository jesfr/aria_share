import asyncio
import ctypes
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QScrollArea, QLabel, QFrame
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QFont

def _force_topmost(hwnd: int):
    ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)

from core import telemetry, voice
from core.ai import ask, save_good_answer
from core.screenshot_watcher import get_last_context


class ChatWorker(QThread):
    reply_ready = pyqtSignal(str)
    local_reply = pyqtSignal(str)   # reponse de la telemetrie, restee sur le PC

    def __init__(self, message: str, history: list):
        super().__init__()
        self.message = message
        self.history = history

    def run(self):
        local = telemetry.try_answer(self.message)
        if local:
            self.local_reply.emit(local)
            asyncio.run(voice.speak(local, source="telemetrie", local_only=True))
            return
        sc_ctx = get_last_context()
        reply = asyncio.run(ask(self.message, self.history, extra_context=sc_ctx))
        self.reply_ready.emit(reply)


class MessageBubble(QFrame):
    def __init__(self, text: str, is_user: bool, question: str = "", parent=None,
                 local: bool = False):
        super().__init__(parent)
        self._text = text
        self._question = question
        self.is_user = is_user

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 2)
        outer.setSpacing(2)

        row = QHBoxLayout()
        row.setSpacing(4)

        label = QLabel(text)
        label.setWordWrap(True)
        label.setFont(QFont("Consolas", 8))
        label.setMaximumWidth(340)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setStyleSheet("background: transparent;")

        if is_user:
            label.setStyleSheet("""
                background: #0d3a55; color: #e0f0ff;
                border-radius: 8px; padding: 6px 10px;
                border: 1px solid #00c8ff44;
            """)
            row.addStretch()
            row.addWidget(label)
        else:
            label.setStyleSheet("""
                background: #0a1e30; color: #c8dce8;
                border-radius: 8px; padding: 6px 10px;
                border: 1px solid #ffffff18;
            """)
            row.addWidget(label)
            if not local:   # pas de « mémoriser » sur la télémétrie
                fb_col = QVBoxLayout()
                fb_col.setSpacing(2)
                fb_col.addStretch()

                btn_style = """
                    QPushButton { background: transparent; border: none;
                                  font-size: 13px; color: #445566; }
                    QPushButton:hover { color: #aaccee; }
                """
                self._btn_up = QPushButton("👍")
                self._btn_up.setFixedSize(22, 22)
                self._btn_up.setStyleSheet(btn_style)
                self._btn_up.setToolTip("Bonne réponse — mémoriser")
                self._btn_up.clicked.connect(self._thumbs_up)

                self._btn_down = QPushButton("👎")
                self._btn_down.setFixedSize(22, 22)
                self._btn_down.setStyleSheet(btn_style)
                self._btn_down.setToolTip("Mauvaise réponse")
                self._btn_down.clicked.connect(self._thumbs_down)

                fb_col.addWidget(self._btn_up)
                fb_col.addWidget(self._btn_down)
                row.addLayout(fb_col)
            row.addStretch()

        outer.addLayout(row)

    def _thumbs_up(self):
        save_good_answer(self._question, self._text)
        self._btn_up.setText("✅")
        self._btn_up.setEnabled(False)
        self._btn_down.setEnabled(False)

    def _thumbs_down(self):
        self._btn_down.setText("❌")
        self._btn_up.setEnabled(False)
        self._btn_down.setEnabled(False)


class ChatPanel(QWidget):
    def __init__(self, history: list, parent=None):
        super().__init__(parent)
        self.history = history
        self._worker = None
        self._last_question = ""
        self._drag_pos = None
        self._init_ui()

    def _init_ui(self):
        self.setWindowTitle("ARIA Share — Chat")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(480, 520)

        # Timer TOPMOST — comme l'overlay, pour survivre aux transitions DirectX fullscreen
        self._topmost_timer = QTimer(self)
        self._topmost_timer.timeout.connect(self._refresh_topmost)
        self._topmost_timer.start(2000)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(0)

        self._inner = QWidget(self)
        self._inner.setObjectName("inner")
        self._inner.setStyleSheet("""
            QWidget#inner {
                background: rgba(8, 18, 32, 215);
                border: 1px solid rgba(0,200,255,130);
                border-radius: 8px;
            }
        """)
        outer.addWidget(self._inner)

        inner_layout = QVBoxLayout(self._inner)
        inner_layout.setContentsMargins(12, 10, 12, 10)
        inner_layout.setSpacing(6)

        # Header
        header = QHBoxLayout()
        title = QLabel("ARIA Share — Chat")
        title.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        title.setStyleSheet("color: #00d4ff;")
        close_btn = QPushButton("✕")
        close_btn.setFixedSize(20, 20)
        close_btn.setStyleSheet("""
            QPushButton { background: transparent; border: none; color: #00c8ff88; font-size: 12px; }
            QPushButton:hover { color: #ff4444; }
        """)
        close_btn.clicked.connect(self.hide)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(close_btn)
        inner_layout.addLayout(header)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color: #00c8ff33;")
        inner_layout.addWidget(sep)

        # Messages
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical { background: #0a1420; width: 6px; border-radius: 3px; }
            QScrollBar::handle:vertical { background: #00c8ff44; border-radius: 3px; }
        """)
        self._msg_container = QWidget()
        self._msg_container.setStyleSheet("background: transparent;")
        self._msg_layout = QVBoxLayout(self._msg_container)
        self._msg_layout.setContentsMargins(0, 0, 0, 0)
        self._msg_layout.setSpacing(4)
        self._msg_layout.addStretch()
        self._scroll.setWidget(self._msg_container)
        inner_layout.addWidget(self._scroll, 1)

        self._thinking_label = QLabel("ARIA réfléchit...")
        self._thinking_label.setFont(QFont("Consolas", 8))
        self._thinking_label.setStyleSheet("color: #00c8ff66; font-style: italic;")
        self._thinking_label.hide()
        inner_layout.addWidget(self._thinking_label)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("color: #00c8ff22;")
        inner_layout.addWidget(sep2)

        # Input
        input_row = QHBoxLayout()
        self._input = QLineEdit()
        self._input.setPlaceholderText("Écris ta question...")
        self._input.setFont(QFont("Consolas", 9))
        self._input.setStyleSheet("""
            QLineEdit { background: #0d1f33; border: 1px solid #00c8ff44;
                        border-radius: 4px; color: #e0e0e0; padding: 6px 10px; }
            QLineEdit:focus { border-color: #00c8ff99; }
        """)
        self._input.returnPressed.connect(self._send)

        self._send_btn = QPushButton("↵")
        self._send_btn.setFixedSize(36, 36)
        self._send_btn.setFont(QFont("Consolas", 14))
        self._send_btn.setStyleSheet("""
            QPushButton { background: #003d55; border: 1px solid #00c8ff66;
                          border-radius: 4px; color: #00d4ff; }
            QPushButton:hover { background: #005070; }
            QPushButton:disabled { color: #336; border-color: #224; }
        """)
        self._send_btn.clicked.connect(self._send)
        input_row.addWidget(self._input, 1)
        input_row.addWidget(self._send_btn)
        inner_layout.addLayout(input_row)

    def _send(self):
        text = self._input.text().strip()
        if not text or self._worker is not None:
            return
        self._last_question = text
        self._input.clear()
        self._add_bubble(text, is_user=True)
        self._thinking_label.show()
        self._send_btn.setEnabled(False)
        self._worker = ChatWorker(text, self.history)
        self._worker.reply_ready.connect(self._on_reply)
        self._worker.local_reply.connect(self._on_local_reply)
        self._worker.finished.connect(self._on_done)
        self._worker.start()

    def _on_reply(self, reply: str):
        self._thinking_label.hide()
        self._add_bubble(reply, is_user=False, question=self._last_question)

    def _on_local_reply(self, reply: str):
        self._thinking_label.hide()
        self._add_bubble(reply, is_user=False, local=True)

    def _on_done(self):
        self._worker = None
        self._send_btn.setEnabled(True)
        self._input.setFocus()

    def _add_bubble(self, text: str, is_user: bool, question: str = "", local: bool = False):
        bubble = MessageBubble(text, is_user, question=question, local=local)
        self._msg_layout.insertWidget(self._msg_layout.count() - 1, bubble)
        QTimer.singleShot(50, lambda: self._scroll.verticalScrollBar().setValue(
            self._scroll.verticalScrollBar().maximum()
        ))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def _refresh_topmost(self):
        if self.isVisible():
            _force_topmost(int(self.winId()))

    def showEvent(self, event):
        super().showEvent(event)
        self._topmost_timer.start(2000)
        _force_topmost(int(self.winId()))

    def hideEvent(self, event):
        super().hideEvent(event)
        self._topmost_timer.stop()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
