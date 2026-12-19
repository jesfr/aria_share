"""Styles étendus Win32 pour la fenêtre overlay (§7.1).

`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`, posés en
plus des flags Qt (`Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
Qt.WindowTransparentForInput`), car Qt seul ne garantit pas C3 (zéro vol de focus)
de façon fiable.

`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` est exposé en config
(`overlay.hide_from_capture`) pour masquer l'overlay des captures OBS.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32

GWL_EXSTYLE = -20

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080

WDA_NONE = 0x00000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

user32.GetWindowLongPtrW.restype = ctypes.c_longlong
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_longlong
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]


def apply_overlay_window_styles(hwnd: int, hide_from_capture: bool = False) -> None:
    current = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    new_style = current | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_style)
    user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if hide_from_capture else WDA_NONE)
