"""Parser Star Citizen (§5.1, confiance ✅) — P1.

Fichier : export XML via le menu Options > Contrôles > Exporter de Star Citizen
(`ActionMaps`). Chaque `<action>` porte un ou plusieurs `<rebind input="...">` —
un par périphérique alternatif (clavier, souris, joystick). Seuls les rebinds
joystick (`js<N>_...`) sont retenus : CLAVIS ne capture ni clavier ni souris
(§2, C1/C2 — RawInput n'est enregistré que pour joystick/gamepad).

Résolution `js<N>` → device_key : chaque `<options type="joystick" instance="N"
Product="... {GUID}"/>` porte un GUID DirectInput au format `PPPPVVVV-...`
(§4.4) — on en extrait VID/PID pour produire le même `device_key` que
`clavis.core.normalize` (`{vid:04x}_{pid:04x}`).

Libellés : pas de `Data\\Localization\\...\\global.ini` extrait du `.p4k` en P1
(dépendance à `unp4k`, question ouverte §15.3) → fallback sur prettification de
l'`action_id` (§5.3), conforme à la méthode imposée par `parsers/base.py`.
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree as ET

from clavis.core.models import Binding, ControlRef, DeviceRef, Profile
from clavis.parsers.base import ProfileRef

game_id = "star_citizen"

# §4.3 : mêmes noms canoniques que clavis.core.normalize.AXIS_USAGE_NAMES, en sens inverse.
_AXIS_NAME_TO_USAGE = {
    "x": 0x30,
    "y": 0x31,
    "z": 0x32,
    "rotx": 0x33,
    "roty": 0x34,
    "rotz": 0x35,
    "slider1": 0x36,
    "dial1": 0x37,
}

_JOYSTICK_TOKEN_RE = re.compile(r"^js(?P<instance>\d+)_(?P<control>.+)$")
_BUTTON_RE = re.compile(r"^button(?P<index>\d+)$")
_HAT_RE = re.compile(r"^hat(?P<index>\d+)_(?P<direction>\w+)$")


def detect_profiles() -> list[ProfileRef]:
    """Découverte auto désactivée en P1 : les emplacements par défaut de Star
    Citizen (§5.1) n'ont pas encore été confirmés sur une installation réelle.
    Utiliser `parse()` directement sur un `ProfileRef` construit à la main."""
    raise NotImplementedError(
        "Détection auto des profils Star Citizen : non implémentée en P1, utiliser parse() directement"
    )


def _device_key_from_guid(guid: str) -> str:
    """§4.4 : GUID DirectInput `PPPPVVVV-0000-...` → device_key `{vid}_{pid}`."""
    hex8 = guid.split("-", 1)[0]
    pid_hex, vid_hex = hex8[:4], hex8[4:8]
    return f"{vid_hex.lower()}_{pid_hex.lower()}"


def _parse_devices(root: ET.Element) -> dict[str, DeviceRef]:
    devices: dict[str, DeviceRef] = {}
    for options in root.findall("options"):
        if options.get("type") != "joystick":
            continue
        instance = options.get("instance")
        product = options.get("Product", "")
        match = re.search(r"\{([0-9A-Fa-f]{8})-", product)
        if instance is None or not match:
            continue
        guid_hex = match.group(1)
        device_key = _device_key_from_guid(guid_hex)
        vendor_id = int(guid_hex[4:8], 16)
        product_id = int(guid_hex[0:4], 16)
        label = product.split("{", 1)[0].strip()
        devices[f"js{instance}"] = DeviceRef(
            device_key=device_key, label=label, vendor_id=vendor_id, product_id=product_id
        )
    return devices


def _prettify(identifier: str, strip_prefix: str = "v_") -> str:
    name = identifier[len(strip_prefix) :] if identifier.startswith(strip_prefix) else identifier
    return " ".join(word.capitalize() for word in name.split("_") if word)


def _parse_control(token: str, devices: dict[str, DeviceRef]) -> ControlRef | None:
    match = _JOYSTICK_TOKEN_RE.match(token)
    if not match:
        return None  # rebind clavier/souris (kb1_.../mo1_...) : hors périmètre CLAVIS
    js_key = f"js{match.group('instance')}"
    device = devices.get(js_key)
    if device is None:
        return None
    control = match.group("control").strip()
    if not control:
        return None  # ex. "js2_ " : action désactivée par l'utilisateur

    button_match = _BUTTON_RE.match(control)
    if button_match:
        return ControlRef(device_key=device.device_key, kind="button", index=int(button_match.group("index")))

    hat_match = _HAT_RE.match(control)
    if hat_match:
        return ControlRef(
            device_key=device.device_key,
            kind="hat",
            index=int(hat_match.group("index")),
            direction=hat_match.group("direction"),
        )

    if control in _AXIS_NAME_TO_USAGE:
        return ControlRef(device_key=device.device_key, kind="axis", index=_AXIS_NAME_TO_USAGE[control])

    return None  # forme non reconnue : dégradation propre (warning), pas d'exception


def parse(ref: ProfileRef) -> Profile:
    warnings: list[str] = []
    tree = ET.parse(ref.path)
    root = tree.getroot()

    devices = _parse_devices(root)
    if not devices:
        warnings.append("Aucun périphérique joystick trouvé dans le profil (balises <options type=\"joystick\">)")

    bindings: list[Binding] = []
    for actionmap in root.findall("actionmap"):
        category = _prettify(actionmap.get("name", ""), strip_prefix="")
        for action in actionmap.findall("action"):
            action_id = action.get("name", "")
            for rebind in action.findall("rebind"):
                token = rebind.get("input", "")
                control = _parse_control(token, devices)
                if control is None:
                    continue
                bindings.append(
                    Binding(
                        control=control,
                        action_id=action_id,
                        label=_prettify(action_id),
                        category=category,
                        source="user",
                        raw={"input": token, "actionmap": actionmap.get("name", "")},
                    )
                )

    from datetime import datetime, timezone

    return Profile(
        game_id=game_id,
        profile_name=root.get("profileName", ref.name),
        devices={key: dev for key, dev in devices.items()},
        bindings=bindings,
        parsed_at=datetime.now(timezone.utc),
        warnings=warnings,
    )


def load(path: str | Path) -> Profile:
    """Raccourci pour charger un export XML sans passer par `detect_profiles()`."""
    path = Path(path)
    return parse(ProfileRef(game_id=game_id, path=path, name=path.stem))
