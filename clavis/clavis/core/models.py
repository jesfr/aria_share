"""Modèle canonique CLAVIS.

Couvre le pipeline complet décrit en §3 de la spec :
capture -> HidEvent -> normalize -> ControlEvent -> state -> resolve -> ResolvedEvent -> bus

Seuls HidEvent et ControlEvent sont exercés en phase P0 (socle). Les modèles de
binding/profil (§6 de la spec) sont posés dès maintenant pour que les parsers de P1+
n'aient pas à les redéfinir.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ControlKind = Literal["button", "hat", "axis"]


class HidEvent(BaseModel):
    """Événement brut tel que produit par la couche capture/ (§3, §4)."""

    ts: float
    device_path: str
    vendor_id: int
    product_id: int
    usage_page: int
    usage: int
    kind: ControlKind
    index: int
    value: int
    direction: str | None = None
    value_min: int | None = None  # axes uniquement : plage logique HID (§7.1 zone morte)
    value_max: int | None = None


class ControlEvent(BaseModel):
    """Événement normalisé : device_id + control_code canoniques (§3, §4.3)."""

    ts: float
    device_key: str
    device_label: str | None
    vendor_id: int
    product_id: int
    kind: ControlKind
    index: int
    direction: str | None
    code: str
    pressed: bool


class ControlRef(BaseModel):
    device_key: str
    kind: ControlKind
    index: int
    direction: str | None = None


class DeviceRef(BaseModel):
    device_key: str
    label: str
    vendor_id: int
    product_id: int
    device_path: str | None = None


class Binding(BaseModel):
    control: ControlRef
    modifiers: list[ControlRef] = []
    action_id: str
    label: str
    category: str
    activation: Literal["press", "hold", "double_tap", "release"] = "press"
    source: Literal["default", "user"] = "user"
    raw: dict = {}


class Profile(BaseModel):
    game_id: str
    profile_name: str
    devices: dict[str, DeviceRef]
    bindings: list[Binding]
    parsed_at: datetime
    warnings: list[str] = []


class ResolvedEvent(BaseModel):
    """Événement publié sur le bus WebSocket (§6, "Événement publié sur le bus")."""

    ts: float
    type: Literal["press", "release", "hold", "double_tap"]
    device: DeviceRef
    control: ControlRef
    modifiers: list[str] = []
    game: str | None
    profile: str | None
    bindings: list[Binding] = []
    unbound: bool = False
