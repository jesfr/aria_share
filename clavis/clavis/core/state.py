"""État inter-événements (§3) : debounce, hold, chords, shift-layers.

P0 n'implémente que le debounce, seul mécanisme nécessaire sans profil de bindings
chargé. Hold / chords / shift-layers dépendent de la résolution de bindings
(§5, §6, `activation` sur `Binding`) et seront ajoutés avec le premier parser (P1).
"""

from __future__ import annotations

from clavis.core.models import ControlEvent


class Debouncer:
    """Ignore les répétitions du même état pour un même contrôle.

    Boutons/hats : ignore les répétitions du même état `pressed` (certains
    firmwares/encodeurs émettent plusieurs rapports HID identiques pour un seul
    appui physique ; on ne garde que les transitions d'état).

    Axes : filtrage anti-spam simple (§7.1) — n'émet que si la valeur brute a
    changé depuis le dernier événement pour ce contrôle. De nombreux devices
    répètent leur état à haute fréquence même sans mouvement réel.
    """

    def __init__(self) -> None:
        self._last_pressed: dict[tuple[str, str], bool] = {}
        self._last_axis_value: dict[tuple[str, str], int] = {}

    def should_emit(self, event: ControlEvent, value: int | None = None) -> bool:
        key = (event.device_key, event.code)
        if event.kind == "axis":
            last_value = self._last_axis_value.get(key)
            self._last_axis_value[key] = value
            return last_value != value
        last = self._last_pressed.get(key)
        self._last_pressed[key] = event.pressed
        return last != event.pressed


class AxisActivationDetector:
    """Traite un axe secondaire comme un bouton virtuel : un seul déclenchement
    par sortie de zone morte, jusqu'au retour au repos (§7.1 anti-spam).

    Utile pour découvrir la fonction d'un axe peu utilisé (rotation, slider,
    molette...) sans qu'un toast ne s'affiche à chaque micro-mouvement — contrairement
    au debounce simple qui déclenche à chaque changement de valeur brute.
    """

    def __init__(self, deadzone_ratio: float = 0.08) -> None:
        self._deadzone_ratio = deadzone_ratio
        self._engaged: dict[tuple[str, str], bool] = {}

    def should_trigger(
        self,
        device_key: str,
        code: str,
        value: int,
        value_min: int | None,
        value_max: int | None,
    ) -> bool:
        if value_min is None or value_max is None or value_max <= value_min:
            return False  # plage logique inconnue : pas de zone morte fiable, on ne déclenche pas
        center = (value_min + value_max) / 2
        deadzone = (value_max - value_min) * self._deadzone_ratio
        key = (device_key, code)
        currently_engaged = abs(value - center) > deadzone
        was_engaged = self._engaged.get(key, False)
        self._engaged[key] = currently_engaged
        return currently_engaged and not was_engaged
