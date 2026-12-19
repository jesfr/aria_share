"""Global hotkey listener — works even when ARIA window is not focused.
Supports keyboard keys and joystick buttons (via pygame).
"""
import threading
import pygame
from pynput import keyboard as kb

_press_callback   = None
_release_callback = None
_kb_listener = None
_joy_thread = None
_running = False
_current_hotkey = "f13"
_joystick_binding: dict | None = None
_joystick_binding_2: dict | None = None
_capture_hotkey: str | None = None
_capture_callback = None

# Compteur de generation (correctif session AO) :
# stop() puis start() enchaines depuis _apply_settings -- l'ancien thread
# joystick, encore dans son clock.tick(), revoyait _running remis a True et
# continuait a tourner : chaque sauvegarde de Parametres ajoutait un thread
# joystick de plus, chacun appelant press_callback sur le meme bouton.
_generation = 0

# Capture "prochaine touche/bouton" pour le dialog Parametres : la touche est
# livree au dialog au lieu de declencher la voix/capture (sinon capturer la
# touche actuelle lancait un enregistrement). Un seul listener clavier et une
# seule lecture de la file d'evenements pygame (deux lecteurs concurrents de
# pygame.event.get() se volaient les evenements).
_capture_next_key = None      # callable(key_str) | None
_capture_next_button = None   # callable(joy_index, button) | None
_swallow_key = None           # touche capturee : son relachement est ignore
_swallow_button: tuple | None = None


def key_to_str(key) -> str:
    """Nom de touche pynput -> chaine relisible par _parse_key()."""
    if hasattr(key, "name") and key.name:
        return key.name
    if getattr(key, "char", None):
        return key.char.lower()
    return str(key)


def capture_next_key(callback):
    """La prochaine touche pressee est passee a callback(key_str) sans rien declencher.
    callback est appele depuis le thread pynput : l'appelant Qt doit relayer par signal."""
    global _capture_next_key
    _capture_next_key = callback


def capture_next_button(callback):
    """Idem pour le prochain bouton joystick : callback(joy_index, button)."""
    global _capture_next_button
    _capture_next_button = callback


def cancel_capture():
    global _capture_next_key, _capture_next_button
    _capture_next_key = None
    _capture_next_button = None


def is_running() -> bool:
    return _running


def _parse_key(hotkey_str: str):
    hotkey_str = hotkey_str.strip().lower()
    # Essaie tous les noms pynput (f13, page_up, home, space, esc, …)
    key = getattr(kb.Key, hotkey_str, None)
    if key is not None:
        return key
    # Alias courants
    aliases = {"escape": "esc", "return": "enter"}
    key = getattr(kb.Key, aliases.get(hotkey_str, ""), None)
    if key is not None:
        return key
    if len(hotkey_str) == 1:
        return kb.KeyCode.from_char(hotkey_str)
    return None


def _on_press(key):
    global _capture_next_key, _swallow_key
    if _capture_next_key is not None:
        cb, _capture_next_key = _capture_next_key, None
        _swallow_key = key
        cb(key_to_str(key))
        return
    target = _parse_key(_current_hotkey)
    if target and key == target:
        if _press_callback:
            _press_callback()
    if _capture_hotkey:
        cap_target = _parse_key(_capture_hotkey)
        if cap_target and key == cap_target and _capture_callback:
            _capture_callback()

def _on_release(key):
    global _swallow_key
    if _swallow_key is not None and key == _swallow_key:
        _swallow_key = None
        return
    target = _parse_key(_current_hotkey)
    if target and key == target:
        if _release_callback:
            _release_callback()


def _joystick_loop(my_generation: int):
    global _capture_next_button, _swallow_button

    # pygame doit tourner dans son propre thread sans display
    pygame.init()
    pygame.joystick.init()

    # Initialiser TOUS les joysticks déjà connectés dès le départ
    # (JOYDEVICEADDED n'est pas émis pour ceux déjà branchés)
    joysticks: dict[int, pygame.joystick.JoystickType] = {}
    for i in range(pygame.joystick.get_count()):
        j = pygame.joystick.Joystick(i)
        j.init()
        joysticks[j.get_instance_id()] = j

    # Table instance_id → index physique, construite une fois au départ
    # et mise à jour si un joystick est branché/débranché
    instance_to_index: dict[int, int] = {}
    for idx, (iid, _) in enumerate(joysticks.items()):
        instance_to_index[iid] = idx

    clock = pygame.time.Clock()
    active_pressed: set[tuple[int, int]] = set()

    def _matches(binding: dict | None, j_idx: int, btn: int) -> bool:
        if not binding:
            return False
        return j_idx == binding.get("joy", -1) and btn == binding.get("button", -1)

    while _running and _generation == my_generation:
        for event in pygame.event.get():
            if event.type == pygame.JOYDEVICEADDED:
                j = pygame.joystick.Joystick(event.device_index)
                j.init()
                iid = j.get_instance_id()
                joysticks[iid] = j
                # Attribuer un index = position dans l'ordre d'apparition
                instance_to_index[iid] = event.device_index

            elif event.type == pygame.JOYDEVICEREMOVED:
                joysticks.pop(event.instance_id, None)
                rem_idx = instance_to_index.get(event.instance_id)
                if rem_idx is not None:
                    active_pressed = {b for b in active_pressed if b[0] != rem_idx}
                    if len(active_pressed) == 0 and _release_callback:
                        _release_callback()

            elif event.type == pygame.JOYBUTTONDOWN and _capture_next_button is not None:
                cb, _capture_next_button = _capture_next_button, None
                joy_index = instance_to_index.get(event.instance_id, -1)
                _swallow_button = (joy_index, event.button)
                cb(joy_index, event.button)

            elif (event.type == pygame.JOYBUTTONUP and _swallow_button is not None
                  and _swallow_button == (instance_to_index.get(event.instance_id, -1), event.button)):
                _swallow_button = None

            elif event.type == pygame.JOYBUTTONDOWN:
                joy_index = instance_to_index.get(event.instance_id, -1)
                if _matches(_joystick_binding, joy_index, event.button) or \
                   _matches(_joystick_binding_2, joy_index, event.button):
                    was_empty = len(active_pressed) == 0
                    active_pressed.add((joy_index, event.button))
                    if was_empty and _press_callback:
                        _press_callback()

            elif event.type == pygame.JOYBUTTONUP:
                joy_index = instance_to_index.get(event.instance_id, -1)
                if (joy_index, event.button) in active_pressed:
                    active_pressed.discard((joy_index, event.button))
                    if len(active_pressed) == 0 and _release_callback:
                        _release_callback()

        clock.tick(60)

    # Pas de pygame.quit() si un start() plus recent a pris le relais : il
    # couperait le sous-systeme joystick du nouveau thread (pygame est global).
    if _generation == my_generation:
        pygame.quit()


def set_capture_hotkey(hotkey: str, callback):
    """Enregistre une hotkey dédiée à la capture d'écran (press uniquement)."""
    global _capture_hotkey, _capture_callback
    _capture_hotkey = hotkey
    _capture_callback = callback


def start(hotkey: str, press_callback, release_callback,
          joystick_binding: dict | None = None,
          joystick_binding_2: dict | None = None):
    global _kb_listener, _joy_thread, _running, _current_hotkey
    global _joystick_binding, _joystick_binding_2
    global _press_callback, _release_callback, _generation
    if _kb_listener:
        _kb_listener.stop()   # jamais deux listeners clavier (double declenchement)
    _generation += 1
    _current_hotkey     = hotkey
    _joystick_binding   = joystick_binding
    _joystick_binding_2 = joystick_binding_2
    _press_callback     = press_callback
    _release_callback   = release_callback
    _running = True

    _kb_listener = kb.Listener(on_press=_on_press, on_release=_on_release)
    _kb_listener.start()

    _joy_thread = threading.Thread(target=_joystick_loop, args=(_generation,),
                                   daemon=True, name="hotkey-joystick")
    _joy_thread.start()


def stop():
    global _running, _kb_listener
    _running = False
    cancel_capture()
    if _kb_listener:
        _kb_listener.stop()
        _kb_listener = None


def list_joysticks() -> list[str]:
    """Liste les joysticks connectés avec leur index physique."""
    pygame.init()
    pygame.joystick.init()
    result = []
    for i in range(pygame.joystick.get_count()):
        j = pygame.joystick.Joystick(i)
        result.append(f"{i}: {j.get_name()}")
    return result
