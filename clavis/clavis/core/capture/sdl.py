"""Backend de secours SDL2 (§4.2).

Plus simple que RawInput, suffisant pour prototyper les couches supérieures, mais
moins fidèle sur les hats et les devices exotiques. Nécessite l'extra `sdl`
(`pip install -e ".[sdl]"`).
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import time
from collections.abc import AsyncIterator

from clavis.core.capture.base import CaptureBackend
from clavis.core.models import HidEvent

# indispensable pour recevoir les événements joystick alors que le jeu a le focus (C4)
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")

_HAT_VALUE_TO_DIRECTION = {
    0x01: "up",
    0x03: "upright",
    0x02: "right",
    0x06: "downright",
    0x04: "down",
    0x0C: "downleft",
    0x08: "left",
    0x09: "upleft",
    0x00: None,
}


class SdlCaptureBackend(CaptureBackend):
    def __init__(self, poll_interval_s: float = 0.004) -> None:
        try:
            import sdl2
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "Backend SDL indisponible : installez l'extra 'sdl' (pip install -e \".[sdl]\")"
            ) from exc

        self._sdl2 = sdl2
        self._poll_interval_s = poll_interval_s
        self._closed = False
        self._joysticks: dict[int, object] = {}

        if sdl2.SDL_Init(sdl2.SDL_INIT_JOYSTICK) != 0:
            raise RuntimeError(f"SDL_Init a échoué : {sdl2.SDL_GetError()}")
        self._open_all_joysticks()

    def _open_all_joysticks(self) -> None:
        sdl2 = self._sdl2
        for i in range(sdl2.SDL_NumJoysticks()):
            joy = sdl2.SDL_JoystickOpen(i)
            if joy:
                instance_id = sdl2.SDL_JoystickInstanceID(joy)
                self._joysticks[instance_id] = joy

    def _device_ids(self, instance_id: int) -> tuple[str, int, int]:
        sdl2 = self._sdl2
        joy = self._joysticks.get(instance_id)
        guid_str = ""
        vendor_id = product_id = 0
        if joy:
            guid = sdl2.SDL_JoystickGetGUID(joy)
            buf = ctypes.create_string_buffer(64)
            sdl2.SDL_JoystickGetGUIDString(guid, buf, 64)
            guid_str = buf.value.decode("ascii", "ignore")
            vendor_id = sdl2.SDL_JoystickGetVendor(joy) or 0
            product_id = sdl2.SDL_JoystickGetProduct(joy) or 0
        return guid_str or f"sdl_joy_{instance_id}", vendor_id, product_id

    async def events(self) -> AsyncIterator[HidEvent]:
        sdl2 = self._sdl2
        event = sdl2.SDL_Event()
        while not self._closed:
            while sdl2.SDL_PollEvent(ctypes.byref(event)) != 0:
                hid_event = self._translate(event)
                if hid_event is not None:
                    yield hid_event
            await asyncio.sleep(self._poll_interval_s)

    def _translate(self, event) -> HidEvent | None:
        sdl2 = self._sdl2
        ts = time.time()

        if event.type == sdl2.SDL_JOYBUTTONDOWN or event.type == sdl2.SDL_JOYBUTTONUP:
            path, vid, pid = self._device_ids(event.jbutton.which)
            return HidEvent(
                ts=ts,
                device_path=path,
                vendor_id=vid,
                product_id=pid,
                usage_page=0x01,
                usage=event.jbutton.button + 1,
                kind="button",
                index=event.jbutton.button + 1,
                value=1 if event.type == sdl2.SDL_JOYBUTTONDOWN else 0,
                direction=None,
            )

        if event.type == sdl2.SDL_JOYHATMOTION:
            path, vid, pid = self._device_ids(event.jhat.which)
            direction = _HAT_VALUE_TO_DIRECTION.get(event.jhat.value)
            return HidEvent(
                ts=ts,
                device_path=path,
                vendor_id=vid,
                product_id=pid,
                usage_page=0x01,
                usage=0x39,
                kind="hat",
                index=event.jhat.hat + 1,
                value=event.jhat.value,
                direction=direction,
            )

        if event.type == sdl2.SDL_JOYAXISMOTION:
            path, vid, pid = self._device_ids(event.jaxis.which)
            return HidEvent(
                ts=ts,
                device_path=path,
                vendor_id=vid,
                product_id=pid,
                usage_page=0x01,
                usage=0x30 + event.jaxis.axis,
                kind="axis",
                index=event.jaxis.axis,
                value=event.jaxis.value,
                direction=None,
                value_min=-32768,  # plage SDL fixe (Sint16), moins fidèle que RawInput (§4.2)
                value_max=32767,
            )

        return None

    async def close(self) -> None:
        self._closed = True
        sdl2 = self._sdl2
        for joy in self._joysticks.values():
            sdl2.SDL_JoystickClose(joy)
        sdl2.SDL_Quit()
