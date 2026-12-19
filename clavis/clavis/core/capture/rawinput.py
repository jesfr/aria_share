"""Capture RawInput Windows (§4.1).

Approche : `RegisterRawInputDevices` avec `RIDEV_INPUTSINK` (reçoit WM_INPUT même
sans focus, C4) sur une fenêtre message-only tournant dans un thread dédié avec sa
propre boucle de messages Win32 (RawInput l'exige). Les rapports HID sont décodés
via l'API HID parser (`HidD_GetPreparsedData`, `HidP_GetButtonCaps`,
`HidP_GetUsages`, `HidP_GetUsageValue`) obtenue directement depuis RawInput
(`RIDI_PREPARSEDDATA`) — CLAVIS n'ouvre jamais de handle sur le périphérique lui-même
(C1).

Les événements sont poussés dans une `queue.Queue` thread-safe consommée côté
asyncio par `events()`.
"""

from __future__ import annotations

import ctypes
import queue
import struct
import threading
import time
from collections.abc import AsyncIterator
from ctypes import wintypes

from clavis.core.capture.base import CaptureBackend
from clavis.core.models import HidEvent

user32 = ctypes.windll.user32
hid = ctypes.windll.hid
kernel32 = ctypes.windll.kernel32

# --- constantes Win32 / RawInput -------------------------------------------------

WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x00FE
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010

RIDEV_INPUTSINK = 0x00000100
RIDEV_DEVNOTIFY = 0x00002000

RID_INPUT = 0x10000003
RID_HEADER = 0x10000005

RIDI_DEVICENAME = 0x20000007
RIDI_DEVICEINFO = 0x2000000B
RIDI_PREPARSEDDATA = 0x20000005

RIM_TYPEHID = 2

HID_USAGE_PAGE_GENERIC = 0x01
HID_USAGE_GENERIC_JOYSTICK = 0x04
HID_USAGE_GENERIC_GAMEPAD = 0x05

HIDP_INPUT = 0

# HIDP_STATUS_SUCCESS = HIDP_ERROR_CODES(0, 0) = 0x00110000 — PAS 0 (piège classique de l'API HID).
HIDP_STATUS_SUCCESS = 0x00110000

HWND_MESSAGE = -3

GIDC_ARRIVAL = 1
GIDC_REMOVAL = 2

CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001

# Codes de canonicalisation §4.3 : Hat Switch usage 0x39, axes 0x30..0x37
HAT_USAGE = 0x39
AXIS_USAGE_NAMES = {
    0x30: "x",
    0x31: "y",
    0x32: "z",
    0x33: "rotx",
    0x34: "roty",
    0x35: "rotz",
    0x36: "slider1",
    0x37: "dial1",
}

# 8 directions de hat, dans l'ordre horaire à partir de "up" (convention usuelle DirectInput)
HAT_DIRECTIONS = [
    "up",
    "upright",
    "right",
    "downright",
    "down",
    "downleft",
    "left",
    "upleft",
]


# --- structures ctypes ------------------------------------------------------------


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class RID_DEVICE_INFO_HID(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("dwType", wintypes.DWORD),
        ("dwVendorId", wintypes.DWORD),
        ("dwProductId", wintypes.DWORD),
        ("dwVersionNumber", wintypes.DWORD),
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


class _HIDP_BUTTON_CAPS_RANGE(ctypes.Structure):
    _fields_ = [
        ("UsageMin", wintypes.USHORT),
        ("UsageMax", wintypes.USHORT),
        ("StringMin", wintypes.USHORT),
        ("StringMax", wintypes.USHORT),
        ("DesignatorMin", wintypes.USHORT),
        ("DesignatorMax", wintypes.USHORT),
        ("DataIndexMin", wintypes.USHORT),
        ("DataIndexMax", wintypes.USHORT),
    ]


class _HIDP_BUTTON_CAPS_NOTRANGE(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("Reserved1", wintypes.USHORT),
        ("StringIndex", wintypes.USHORT),
        ("Reserved2", wintypes.USHORT),
        ("DesignatorIndex", wintypes.USHORT),
        ("Reserved3", wintypes.USHORT),
        ("DataIndex", wintypes.USHORT),
        ("Reserved4", wintypes.USHORT),
    ]


class _HIDP_CAPS_UNION(ctypes.Union):
    _fields_ = [("Range", _HIDP_BUTTON_CAPS_RANGE), ("NotRange", _HIDP_BUTTON_CAPS_NOTRANGE)]


class HIDP_BUTTON_CAPS(ctypes.Structure):
    _fields_ = [
        ("UsagePage", wintypes.USHORT),
        ("ReportID", ctypes.c_ubyte),
        ("IsAlias", wintypes.BOOLEAN),
        ("BitField", wintypes.USHORT),
        ("LinkCollection", wintypes.USHORT),
        ("LinkUsage", wintypes.USHORT),
        ("LinkUsagePage", wintypes.USHORT),
        ("IsRange", wintypes.BOOLEAN),
        ("IsStringRange", wintypes.BOOLEAN),
        ("IsDesignatorRange", wintypes.BOOLEAN),
        ("IsAbsolute", wintypes.BOOLEAN),
        ("Reserved", wintypes.ULONG * 10),
        ("u", _HIDP_CAPS_UNION),
    ]


class HIDP_VALUE_CAPS(ctypes.Structure):
    _fields_ = [
        ("UsagePage", wintypes.USHORT),
        ("ReportID", ctypes.c_ubyte),
        ("IsAlias", wintypes.BOOLEAN),
        ("BitField", wintypes.USHORT),
        ("LinkCollection", wintypes.USHORT),
        ("LinkUsage", wintypes.USHORT),
        ("LinkUsagePage", wintypes.USHORT),
        ("IsRange", wintypes.BOOLEAN),
        ("IsStringRange", wintypes.BOOLEAN),
        ("IsDesignatorRange", wintypes.BOOLEAN),
        ("IsAbsolute", wintypes.BOOLEAN),
        ("HasNull", wintypes.BOOLEAN),
        ("Reserved", ctypes.c_ubyte),
        ("BitSize", wintypes.USHORT),
        ("ReportCount", wintypes.USHORT),
        ("Reserved2", wintypes.USHORT * 5),
        ("UnitsExp", wintypes.ULONG),
        ("Units", wintypes.ULONG),
        ("LogicalMin", ctypes.c_long),
        ("LogicalMax", ctypes.c_long),
        ("PhysicalMin", ctypes.c_long),
        ("PhysicalMax", ctypes.c_long),
        ("u", _HIDP_CAPS_UNION),
    ]


class USAGE_AND_PAGE(ctypes.Structure):
    _fields_ = [("Usage", wintypes.USHORT), ("UsagePage", wintypes.USHORT)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_long, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


# --- prototypes explicites -------------------------------------------------------
# Indispensable en 64 bits : sans argtypes/restype, ctypes suppose des `int` 32 bits
# pour les valeurs de retour (HMODULE, HWND, ATOM...), qui débordent silencieusement
# ou lèvent un OverflowError dès qu'un pointeur dépasse 0x7FFFFFFF.

kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

user32.RegisterClassExW.restype = wintypes.ATOM
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]

user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]

user32.DefWindowProcW.restype = ctypes.c_longlong
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

user32.GetMessageW.restype = ctypes.c_int
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]

user32.TranslateMessage.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]

user32.DispatchMessageW.restype = ctypes.c_longlong
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

user32.PostQuitMessage.restype = None
user32.PostQuitMessage.argtypes = [ctypes.c_int]

user32.PostMessageW.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

user32.RegisterRawInputDevices.restype = wintypes.BOOL
user32.RegisterRawInputDevices.argtypes = [
    ctypes.POINTER(RAWINPUTDEVICE),
    wintypes.UINT,
    wintypes.UINT,
]

user32.GetRawInputData.restype = wintypes.UINT
user32.GetRawInputData.argtypes = [
    wintypes.HANDLE,
    wintypes.UINT,
    wintypes.LPVOID,
    ctypes.POINTER(wintypes.UINT),
    wintypes.UINT,
]

user32.GetRawInputDeviceInfoW.restype = ctypes.c_longlong
user32.GetRawInputDeviceInfoW.argtypes = [
    wintypes.HANDLE,
    wintypes.UINT,
    wintypes.LPVOID,
    ctypes.POINTER(wintypes.UINT),
]

hid.HidP_GetCaps.restype = ctypes.c_long
hid.HidP_GetCaps.argtypes = [wintypes.LPVOID, ctypes.POINTER(HIDP_CAPS)]

hid.HidP_GetButtonCaps.restype = ctypes.c_long
hid.HidP_GetButtonCaps.argtypes = [
    ctypes.c_int,
    ctypes.POINTER(HIDP_BUTTON_CAPS),
    ctypes.POINTER(wintypes.USHORT),
    wintypes.LPVOID,
]

hid.HidP_GetValueCaps.restype = ctypes.c_long
hid.HidP_GetValueCaps.argtypes = [
    ctypes.c_int,
    ctypes.POINTER(HIDP_VALUE_CAPS),
    ctypes.POINTER(wintypes.USHORT),
    wintypes.LPVOID,
]

hid.HidP_GetUsages.restype = ctypes.c_long
hid.HidP_GetUsages.argtypes = [
    ctypes.c_int,
    wintypes.USHORT,
    wintypes.USHORT,
    ctypes.POINTER(wintypes.USHORT),
    ctypes.POINTER(wintypes.ULONG),
    wintypes.LPVOID,
    ctypes.c_char_p,
    wintypes.ULONG,
]

hid.HidP_GetUsageValue.restype = ctypes.c_long
hid.HidP_GetUsageValue.argtypes = [
    ctypes.c_int,
    wintypes.USHORT,
    wintypes.USHORT,
    wintypes.USHORT,
    ctypes.POINTER(wintypes.ULONG),
    wintypes.LPVOID,
    ctypes.c_char_p,
    wintypes.ULONG,
]


class _DeviceCache:
    """Caps HID + état des boutons/hats précédents pour un device (par hDevice)."""

    __slots__ = (
        "vendor_id",
        "product_id",
        "button_caps",
        "value_caps",
        "pressed_usages",
        "_preparsed",
    )

    def __init__(self, vendor_id: int, product_id: int) -> None:
        self.vendor_id = vendor_id
        self.product_id = product_id
        self.button_caps: list[HIDP_BUTTON_CAPS] = []
        self.value_caps: list[HIDP_VALUE_CAPS] = []
        self.pressed_usages: set[int] = set()
        self._preparsed = None


class RawInputCaptureBackend(CaptureBackend):
    """Backend de capture RawInput. Un seul par processus (une seule fenêtre message-only)."""

    def __init__(self) -> None:
        self._queue: queue.Queue[HidEvent | None] = queue.Queue()
        self._devices: dict[int, _DeviceCache] = {}
        self._hwnd: int | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._wndproc_ref = WNDPROC(self._wndproc)
        self._start()

    # -- boucle de messages Win32 (thread dédié, C4 exige un message loop natif) --

    def _start(self) -> None:
        self._thread = threading.Thread(target=self._run_message_loop, name="clavis-rawinput", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=5):
            raise RuntimeError("RawInput: la fenêtre message-only n'a pas démarré à temps")

    def _run_message_loop(self) -> None:
        class_name = "ClavisRawInputMessageWindow"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = CS_HREDRAW | CS_VREDRAW
        wc.lpfnWndProc = ctypes.cast(self._wndproc_ref, ctypes.c_void_p)
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0,
            class_name,
            "CLAVIS RawInput",
            0,
            0,
            0,
            0,
            0,
            ctypes.c_void_p(HWND_MESSAGE),
            None,
            wc.hInstance,
            None,
        )
        if not hwnd:
            self._ready.set()
            raise RuntimeError(f"RawInput: CreateWindowExW a échoué (erreur {kernel32.GetLastError()})")
        self._hwnd = hwnd

        devices = (RAWINPUTDEVICE * 2)()
        for i, usage in enumerate((HID_USAGE_GENERIC_JOYSTICK, HID_USAGE_GENERIC_GAMEPAD)):
            devices[i].usUsagePage = HID_USAGE_PAGE_GENERIC
            devices[i].usUsage = usage
            devices[i].dwFlags = RIDEV_INPUTSINK | RIDEV_DEVNOTIFY
            devices[i].hwndTarget = hwnd

        if not user32.RegisterRawInputDevices(devices, 2, ctypes.sizeof(RAWINPUTDEVICE)):
            self._ready.set()
            raise RuntimeError(f"RawInput: RegisterRawInputDevices a échoué (erreur {kernel32.GetLastError()})")

        self._ready.set()

        msg = wintypes.MSG()
        while not self._stop.is_set():
            result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if result <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_INPUT:
            try:
                self._handle_wm_input(lparam)
            except Exception:
                pass  # dégradation propre : un rapport mal formé ne doit pas tuer la boucle
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        if msg == WM_INPUT_DEVICE_CHANGE:
            hdevice = lparam
            if wparam == GIDC_REMOVAL:
                self._devices.pop(hdevice, None)
            return 0
        if msg in (WM_DESTROY, WM_CLOSE):
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # -- décodage RawInput → HidEvent -------------------------------------------

    def _handle_wm_input(self, lparam: int) -> None:
        ts = time.time()
        size = wintypes.UINT(0)
        user32.GetRawInputData(
            ctypes.c_void_p(lparam), RID_INPUT, None, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER)
        )
        if size.value == 0:
            return
        buf = ctypes.create_string_buffer(size.value)
        copied = user32.GetRawInputData(
            ctypes.c_void_p(lparam), RID_INPUT, buf, ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER)
        )
        if copied != size.value:
            return

        header = RAWINPUTHEADER.from_buffer_copy(buf, 0)
        if header.dwType != RIM_TYPEHID:
            return

        header_size = ctypes.sizeof(RAWINPUTHEADER)
        dw_size_hid, dw_count = struct.unpack_from("<II", buf.raw, header_size)
        if dw_count == 0 or dw_size_hid == 0:
            return
        report_offset = header_size + 8
        report = bytes(buf.raw[report_offset : report_offset + dw_size_hid])

        cache = self._get_or_build_cache(header.hDevice)
        if cache is None:
            return

        self._emit_button_events(ts, header.hDevice, cache, report)
        self._emit_hat_and_axis_events(ts, header.hDevice, cache, report)

    def _get_or_build_cache(self, hdevice: int) -> _DeviceCache | None:
        cache = self._devices.get(hdevice)
        if cache is not None:
            return cache

        info = RID_DEVICE_INFO_HID()
        cb_size = wintypes.UINT(ctypes.sizeof(RID_DEVICE_INFO_HID) + 8)
        # RID_DEVICE_INFO a un layout {cbSize, dwType} suivi de l'union — on lit dwVendorId etc.
        # via GetRawInputDeviceInfoW(RIDI_DEVICEINFO) sur un buffer de la bonne taille.
        buf = ctypes.create_string_buffer(cb_size.value)
        struct.pack_into("<II", buf, 0, cb_size.value, RIM_TYPEHID)
        size = wintypes.UINT(cb_size.value)
        if user32.GetRawInputDeviceInfoW(hdevice, RIDI_DEVICEINFO, buf, ctypes.byref(size)) <= 0:
            return None
        vendor_id, product_id = struct.unpack_from("<II", buf.raw, 8)

        pp_size = wintypes.UINT(0)
        user32.GetRawInputDeviceInfoW(hdevice, RIDI_PREPARSEDDATA, None, ctypes.byref(pp_size))
        if pp_size.value == 0:
            return None
        preparsed = ctypes.create_string_buffer(pp_size.value)
        if user32.GetRawInputDeviceInfoW(hdevice, RIDI_PREPARSEDDATA, preparsed, ctypes.byref(pp_size)) <= 0:
            return None

        caps = HIDP_CAPS()
        if hid.HidP_GetCaps(preparsed, ctypes.byref(caps)) != HIDP_STATUS_SUCCESS:
            return None

        cache = _DeviceCache(vendor_id, product_id)

        n_button_caps = wintypes.USHORT(caps.NumberInputButtonCaps)
        if n_button_caps.value:
            button_caps = (HIDP_BUTTON_CAPS * n_button_caps.value)()
            if (
                hid.HidP_GetButtonCaps(HIDP_INPUT, button_caps, ctypes.byref(n_button_caps), preparsed)
                == HIDP_STATUS_SUCCESS
            ):
                cache.button_caps = list(button_caps)[: n_button_caps.value]

        n_value_caps = wintypes.USHORT(caps.NumberInputValueCaps)
        if n_value_caps.value:
            value_caps = (HIDP_VALUE_CAPS * n_value_caps.value)()
            if (
                hid.HidP_GetValueCaps(HIDP_INPUT, value_caps, ctypes.byref(n_value_caps), preparsed)
                == HIDP_STATUS_SUCCESS
            ):
                cache.value_caps = list(value_caps)[: n_value_caps.value]

        # on garde le blob preparsed vivant, attaché au cache, pour les appels suivants
        cache._preparsed = preparsed  # type: ignore[attr-defined]
        self._devices[hdevice] = cache
        return cache

    def _emit_button_events(self, ts: float, hdevice: int, cache: _DeviceCache, report: bytes) -> None:
        preparsed = getattr(cache, "_preparsed", None)
        if preparsed is None or not cache.button_caps:
            return
        for bc in cache.button_caps:
            usage_page = bc.UsagePage
            usage_min = bc.u.Range.UsageMin if bc.IsRange else bc.u.NotRange.Usage
            usage_max = bc.u.Range.UsageMax if bc.IsRange else bc.u.NotRange.Usage
            max_usages = max(1, usage_max - usage_min + 1)
            usage_list = (wintypes.USHORT * max_usages)()
            n_usages = wintypes.ULONG(max_usages)
            report_buf = ctypes.create_string_buffer(report, len(report))
            status = hid.HidP_GetUsages(
                HIDP_INPUT,
                wintypes.USHORT(usage_page),
                wintypes.USHORT(0),
                usage_list,
                ctypes.byref(n_usages),
                preparsed,
                report_buf,
                wintypes.ULONG(len(report)),
            )
            if status != HIDP_STATUS_SUCCESS:
                continue
            current = set(usage_list[: n_usages.value])
            newly_pressed = current - cache.pressed_usages
            newly_released = cache.pressed_usages - current
            for usage in sorted(newly_pressed):
                self._push(ts, hdevice, cache, "button", usage - usage_min + 1, None, 1)
            for usage in sorted(newly_released):
                self._push(ts, hdevice, cache, "button", usage - usage_min + 1, None, 0)
            cache.pressed_usages = current

    def _emit_hat_and_axis_events(self, ts: float, hdevice: int, cache: _DeviceCache, report: bytes) -> None:
        preparsed = getattr(cache, "_preparsed", None)
        if preparsed is None or not cache.value_caps:
            return
        report_buf = ctypes.create_string_buffer(report, len(report))
        for vc in cache.value_caps:
            usage = vc.u.Range.UsageMin if vc.IsRange else vc.u.NotRange.Usage
            value = wintypes.ULONG(0)
            status = hid.HidP_GetUsageValue(
                HIDP_INPUT,
                wintypes.USHORT(vc.UsagePage),
                wintypes.USHORT(0),
                wintypes.USHORT(usage),
                ctypes.byref(value),
                preparsed,
                report_buf,
                wintypes.ULONG(len(report)),
            )
            if status != HIDP_STATUS_SUCCESS:
                continue

            if usage == HAT_USAGE:
                raw = value.value
                # normalisation §4.3 : la plage varie selon le firmware (0..7, 1..8, ou
                # une valeur hors plage = position neutre), à confirmer en calibration réelle.
                span = vc.LogicalMax - vc.LogicalMin + 1
                if span <= 0 or raw < vc.LogicalMin or raw > vc.LogicalMax:
                    direction = None
                else:
                    idx = (raw - vc.LogicalMin) * 8 // span
                    direction = HAT_DIRECTIONS[idx % 8]
                self._push(ts, hdevice, cache, "hat", 1, direction, raw)
            elif usage in AXIS_USAGE_NAMES:
                self._push(
                    ts, hdevice, cache, "axis", usage, None, value.value,
                    value_min=vc.LogicalMin, value_max=vc.LogicalMax,
                )

    def _push(
        self,
        ts: float,
        hdevice: int,
        cache: _DeviceCache,
        kind: str,
        index: int,
        direction: str | None,
        value: int,
        value_min: int | None = None,
        value_max: int | None = None,
    ) -> None:
        event = HidEvent(
            ts=ts,
            device_path=str(hdevice),
            vendor_id=cache.vendor_id,
            product_id=cache.product_id,
            usage_page=HID_USAGE_PAGE_GENERIC,
            usage=index,
            kind=kind,  # type: ignore[arg-type]
            index=index,
            value=value,
            direction=direction,
            value_min=value_min,
            value_max=value_max,
        )
        self._queue.put(event)

    # -- interface CaptureBackend -------------------------------------------------

    async def events(self) -> AsyncIterator[HidEvent]:
        import asyncio

        loop = asyncio.get_event_loop()
        while not self._stop.is_set():
            event = await loop.run_in_executor(None, self._queue.get)
            if event is None:
                return
            yield event

    async def close(self) -> None:
        self._stop.set()
        self._queue.put(None)
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
        if self._thread:
            self._thread.join(timeout=2)
