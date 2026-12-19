"""
core/hotkey.py (session AQ, refonte Parametres) :

1. Meme bug que les 6 threads "hud-watcher" (session AO) : _apply_settings
   enchaine hotkey.stop() puis hotkey.start() ; l'ancien thread joystick,
   encore dans son clock.tick(), revoyait _running remis a True et continuait
   -- chaque Enregistrer ajoutait un thread joystick de plus, chacun appelant
   press_callback sur le meme bouton. Corrige par un compteur _generation.
2. Capture "prochaine touche/bouton" pour le dialog Parametres : la touche
   capturee est livree au dialog et ne declenche NI la voix NI la capture
   d'ecran (ni a l'appui, ni au relachement).

Aucun vrai listener clavier ni vrai joystick : pynput et pygame sont remplaces
par des faux dans le module.
"""
import threading
import time
import types

import pygame as real_pygame
import pytest
from pynput import keyboard as kb

import core.hotkey as hk


class _FakeListener:
    def __init__(self, on_press=None, on_release=None):
        self.stopped = False

    def start(self):
        pass

    def stop(self):
        self.stopped = True


def _fake_pygame(events: list | None = None, instance_id: int = 5):
    """pygame minimal : un joystick (index 0, instance_id donne), file d'evenements scriptee."""
    queue = list(events or [])

    class _Joy:
        def __init__(self, i):
            pass

        def init(self):
            pass

        def get_instance_id(self):
            return instance_id

    class _Clock:
        def tick(self, fps):
            time.sleep(0.02)

    def _get():
        out = list(queue)
        queue.clear()
        return out

    return types.SimpleNamespace(
        init=lambda: None, quit=lambda: None,
        joystick=types.SimpleNamespace(init=lambda: None, get_count=lambda: 1, Joystick=_Joy),
        event=types.SimpleNamespace(get=_get),
        time=types.SimpleNamespace(Clock=_Clock),
        JOYDEVICEADDED=real_pygame.JOYDEVICEADDED, JOYDEVICEREMOVED=real_pygame.JOYDEVICEREMOVED,
        JOYBUTTONDOWN=real_pygame.JOYBUTTONDOWN, JOYBUTTONUP=real_pygame.JOYBUTTONUP,
    )


@pytest.fixture
def fake_io(monkeypatch):
    monkeypatch.setattr(hk.kb, "Listener", _FakeListener)
    monkeypatch.setattr(hk, "pygame", _fake_pygame())
    yield monkeypatch
    hk.stop()
    time.sleep(0.1)
    hk._swallow_key = None
    hk._swallow_button = None


def _joy_threads():
    return [t for t in threading.enumerate() if t.name == "hotkey-joystick" and t.is_alive()]


def test_stop_start_does_not_accumulate_joystick_threads(fake_io):
    for _ in range(4):   # 4 "Enregistrer" successifs
        hk.stop()
        hk.start("page_up", lambda: None, lambda: None, {"joy": 0, "button": 1})
    time.sleep(0.2)
    assert len(_joy_threads()) == 1


def test_captured_key_does_not_trigger_voice(fake_io):
    pressed, released, got = [], [], []
    hk.start("page_up", lambda: pressed.append(1), lambda: released.append(1))
    hk.capture_next_key(got.append)

    hk._on_press(kb.Key.page_up)
    hk._on_release(kb.Key.page_up)
    assert got == ["page_up"]
    assert pressed == [] and released == [], "la touche capturee ne doit pas lancer l'enregistrement"

    # Capture consommee : l'appui suivant fonctionne normalement
    hk._on_press(kb.Key.page_up)
    hk._on_release(kb.Key.page_up)
    assert pressed == [1] and released == [1]


def test_captured_key_does_not_trigger_screen_capture(fake_io):
    shots, got = [], []
    hk.start("page_up", lambda: None, lambda: None)
    hk.set_capture_hotkey("page_down", lambda: shots.append(1))
    hk.capture_next_key(got.append)
    hk._on_press(kb.Key.page_down)
    assert got == ["page_down"] and shots == []


def test_cancel_capture(fake_io):
    pressed, got = [], []
    hk.start("page_up", lambda: pressed.append(1), lambda: None)
    hk.capture_next_key(got.append)
    hk.cancel_capture()
    hk._on_press(kb.Key.page_up)
    assert got == [] and pressed == [1]


def test_key_to_str_roundtrips_through_parse_key():
    for key in (kb.Key.page_up, kb.Key.f13, kb.KeyCode.from_char("x")):
        assert hk._parse_key(hk.key_to_str(key)) == key


def test_captured_joystick_button_does_not_trigger_voice(fake_io):
    pressed, released, got = [], [], []
    down = types.SimpleNamespace(type=real_pygame.JOYBUTTONDOWN, instance_id=5, button=30)
    up = types.SimpleNamespace(type=real_pygame.JOYBUTTONUP, instance_id=5, button=30)
    fake_io.setattr(hk, "pygame", _fake_pygame([down, up]))
    hk.capture_next_button(lambda j, b: got.append((j, b)))
    hk.start("page_up", lambda: pressed.append(1), lambda: released.append(1),
             {"joy": 0, "button": 30})   # meme bouton que le binding actuel
    time.sleep(0.2)
    assert got == [(0, 30)]
    assert pressed == [] and released == []


def test_secondary_joystick_binding_triggers_callbacks(fake_io):
    pressed, released = [], []
    down = types.SimpleNamespace(type=real_pygame.JOYBUTTONDOWN, instance_id=5, button=22)
    up = types.SimpleNamespace(type=real_pygame.JOYBUTTONUP, instance_id=5, button=22)
    fake_io.setattr(hk, "pygame", _fake_pygame([down, up]))
    hk.start("page_up", lambda: pressed.append(1), lambda: released.append(1),
             joystick_binding={"joy": 0, "button": 10},
             joystick_binding_2={"joy": 0, "button": 22})
    time.sleep(0.2)
    assert len(pressed) == 1 and len(released) == 1


def test_dual_joystick_overlap_keeps_recording_until_both_released(fake_io):
    pressed, released = [], []
    down1 = types.SimpleNamespace(type=real_pygame.JOYBUTTONDOWN, instance_id=5, button=10)
    down2 = types.SimpleNamespace(type=real_pygame.JOYBUTTONDOWN, instance_id=5, button=20)
    up1 = types.SimpleNamespace(type=real_pygame.JOYBUTTONUP, instance_id=5, button=10)
    up2 = types.SimpleNamespace(type=real_pygame.JOYBUTTONUP, instance_id=5, button=20)
    fake_io.setattr(hk, "pygame", _fake_pygame([down1, down2, up1, up2]))
    hk.start("page_up", lambda: pressed.append(1), lambda: released.append(1),
             joystick_binding={"joy": 0, "button": 10},
             joystick_binding_2={"joy": 0, "button": 20})
    time.sleep(0.2)
    # pressed triggered once on down1; up1 did not trigger release because down2 was held;
    # release triggered once on up2 when all buttons released.
    assert len(pressed) == 1 and len(released) == 1

