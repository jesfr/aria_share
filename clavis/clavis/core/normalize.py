"""Normalisation HidEvent → ControlEvent (§3, §4.3, §4.4).

Produit un `device_key` et un `control_code` canoniques. En l'absence d'assistant
de calibration (§7.4, prévu en P3), le `device_key` retombe sur `vendor_product`
(§4.4) : suffisant tant qu'un seul exemplaire d'un modèle de device est branché,
mais ne distingue pas deux devices identiques (deux T16000M par ex.) — c'est le
problème connu documenté dans la spec, résolu plus tard par la persistance du
mapping par chemin device.
"""

from __future__ import annotations

from clavis.core.models import ControlEvent, HidEvent

# §4.3 : correspondance usage HID axe → nom canonique. rawinput.py fournit déjà
# l'usage HID comme `index` pour les axes ; sdl.py (fallback, moins fidèle) fournit
# un numéro d'axe SDL brut qui n'est pas garanti correspondre à cette table.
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


def device_key(event: HidEvent) -> str:
    return f"{event.vendor_id:04x}_{event.product_id:04x}"


def control_code_for(kind: str, index: int, direction: str | None) -> str:
    """Même format que `control_code`, mais depuis des champs bruts (kind/index/
    direction) plutôt qu'un `HidEvent` — utile pour dériver le code d'un
    `ControlRef` de binding (ex. résultat de recherche inverse, §7.1 mode 4)."""
    if kind == "button":
        return f"btn{index}"
    if kind == "hat":
        return f"hat{index}_{direction or 'center'}"
    if kind == "axis":
        return AXIS_USAGE_NAMES.get(index, f"axis{index}")
    return f"{kind}{index}"


def control_code(event: HidEvent) -> str:
    return control_code_for(event.kind, event.index, event.direction)


def normalize(event: HidEvent) -> ControlEvent:
    pressed = event.value != 0 if event.kind != "axis" else True
    return ControlEvent(
        ts=event.ts,
        device_key=device_key(event),
        device_label=None,
        vendor_id=event.vendor_id,
        product_id=event.product_id,
        kind=event.kind,
        index=event.index,
        direction=event.direction,
        code=control_code(event),
        pressed=pressed,
    )
