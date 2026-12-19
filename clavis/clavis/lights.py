"""Pont Home Assistant — pilote les lumières de l'« antre » depuis les boutons
du HOTAS, via un webhook JSON local déjà testé côté Home Assistant.

Chaque contrôle physique (bouton/hat) peut être associé à un `LightEffect`.
L'envoi HTTP ne doit jamais bloquer la détection : `HomeAssistantBridge`
délègue chaque requête à un pool de threads dédié, avec un timeout de 2 s et
les erreurs seulement journalisées (jamais levées).

Anti-rebond (150 ms) uniquement sur l'appui — pas sur le relâchement, qui ne
sert qu'à terminer un "clignoter tant que j'appuie" (`clignoter_hold`).
Une déconnexion manette n'est pas gérée côté client : Home Assistant arrête
déjà tout clignotement en cours au bout de 60 s de son côté.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from clavis.core.models import ControlEvent

DEBOUNCE_MS = 150
REQUEST_TIMEOUT_S = 2.0
# Après un "clignoter_fin", Home Assistant restaure lui-même l'état d'avant de
# façon asynchrone : un "eteindre" envoyé trop tôt peut être écrasé par cette
# restauration (lumières qui restent allumées par intermittence). On laisse
# donc passer ce délai avant de forcer l'extinction.
FIN_OFF_DELAY_S = 0.4

# (identifiant Home Assistant, libellé affiché) — seules lumières pilotables (§ "antre")
AVAILABLE_LIGHTS: list[tuple[str, str]] = [
    ("controller_rgb_284662", "Controller RGB 284662"),
    ("controller_rgb_ir_ddc4e4", "Controller RGB IR DDC4E4"),
    ("lampe_ambiance", "Lampe ambiance"),
    ("lampe_bureau_antre", "Lampe bureau antre"),
    ("1a_1", "Spot 1A-1"),
    ("1a_2", "Spot 1A-2"),
    ("1a_3", "Spot 1A-3"),
    ("1b_1", "Spot 1B-1"),
    ("1b_2", "Spot 1B-2"),
    ("1b_3", "Spot 1B-3"),
    ("ruban_led_2", "Ruban LED 2"),
    ("eurodomest_hdmi_sync_box", "HDMI sync box"),
]

ACTIONS = [
    "allumer",
    "eteindre",
    "basculer",
    "couleur",
    "clignoter",
    "clignoter_hold",
    "allumer_timer",
    "sequence",
]
ACTION_LABELS = {
    "allumer": "Allumer",
    "eteindre": "Éteindre",
    "basculer": "Basculer",
    "couleur": "Changer de couleur",
    "clignoter": "Clignoter X fois",
    "clignoter_hold": "Clignoter tant que j'appuie",
    "allumer_timer": "Allumer pendant X secondes",
    "sequence": "Chenillard (une lumière après l'autre)",
}

# Actions orchestrées côté CLAVIS (plusieurs appels HA espacés dans le temps),
# jamais envoyées telles quelles au webhook — qui ne connaît que les actions
# "allumer"/"eteindre" déjà documentées.
_CLIENT_ORCHESTRATED_ACTIONS = {"allumer_timer", "sequence"}


def control_key(device_key: str, kind: str, index: int, direction: str | None) -> str:
    return f"{device_key}:{kind}:{index}:{direction or ''}"


@dataclass
class LightEffect:
    action: str
    couleur: list[int] | None = None  # [r, g, b], 0-255
    luminosite: int | None = None  # 1-100
    fois: int | None = None  # "clignoter" seulement, 1-10
    vitesse: int | None = None  # ms entre deux états/lumières, 100-2000
    lumieres: list[str] | None = None  # None = toutes les lumières de l'antre
    duree: int | None = None  # "allumer_timer" seulement, secondes avant extinction auto
    eteindre_fin: bool = False  # "clignoter_hold" : éteint les lumières après le relâchement

    def to_payload(self, action_override: str | None = None) -> dict[str, Any]:
        """Jamais appelé avec `action in _CLIENT_ORCHESTRATED_ACTIONS` sans
        `action_override` : ce ne sont pas des actions connues du webhook HA,
        seul `allumer`/`eteindre` (passés via l'override) le sont."""
        payload: dict[str, Any] = {"action": action_override or self.action}
        if self.couleur:
            payload["couleur"] = list(self.couleur)
        if self.luminosite is not None:
            payload["luminosite"] = self.luminosite
        if self.action == "clignoter" and self.fois is not None:
            payload["fois"] = self.fois
        if self.action in ("clignoter", "clignoter_hold") and self.vitesse is not None:
            payload["vitesse"] = self.vitesse
        if self.lumieres:
            payload["lumieres"] = list(self.lumieres)
        return payload


class LightsConfig:
    """Persistance JSON locale (webhook + associations + mode jeu). Contient
    l'adresse du webhook : à ne jamais commiter (cf. .gitignore)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self.enabled: bool = True
        self.webhook_url: str = ""
        self.bindings: dict[str, LightEffect] = {}
        self.game_mode_auto: bool = True
        self.game_mode_couleur: list[int] = [0, 0, 255]
        self.game_mode_luminosite: int = 35
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        self.enabled = bool(data.get("enabled", True))
        self.webhook_url = data.get("webhook_url", "")
        self.bindings = {key: LightEffect(**effect) for key, effect in data.get("bindings", {}).items()}
        game_mode = data.get("game_mode", {})
        self.game_mode_auto = bool(game_mode.get("auto", True))
        self.game_mode_couleur = game_mode.get("couleur", [0, 0, 255])
        self.game_mode_luminosite = game_mode.get("luminosite", 35)

    def save(self) -> None:
        data = {
            "enabled": self.enabled,
            "webhook_url": self.webhook_url,
            "bindings": {key: asdict(effect) for key, effect in self.bindings.items()},
            "game_mode": {
                "auto": self.game_mode_auto,
                "couleur": self.game_mode_couleur,
                "luminosite": self.game_mode_luminosite,
            },
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def set_binding(self, key: str, effect: LightEffect | None) -> None:
        if effect is None:
            self.bindings.pop(key, None)
        else:
            self.bindings[key] = effect
        self.save()


def _post_webhook(webhook_url: str, payload: dict[str, Any]) -> None:
    try:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            webhook_url, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
            resp.read()
    except Exception as exc:  # jamais bloquer/planter la détection pour un souci réseau
        print(f"[clavis lights] envoi échoué ({payload.get('action')}) : {exc}")


class HomeAssistantBridge:
    def __init__(
        self,
        config: LightsConfig,
        use_executor: bool = True,
        sender: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self._config = config
        self._sender = sender or _post_webhook
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="clavis-lights") if use_executor else None
        self._lock = threading.Lock()
        self._last_press_ts: dict[str, float] = {}
        self._holding: set[str] = set()
        self._game_active = False

    @property
    def config(self) -> LightsConfig:
        return self._config

    def _send(self, payload: dict[str, Any]) -> None:
        if not self._config.webhook_url:
            return
        if self._executor is not None:
            try:
                self._executor.submit(self._sender, self._config.webhook_url, payload)
            except RuntimeError:
                pass  # pool déjà fermé (fin de programme) : rien à faire
        else:
            self._sender(self._config.webhook_url, payload)

    def _run_background(self, fn: Callable[[], None]) -> None:
        """Pour les effets orchestrés côté CLAVIS (plusieurs appels espacés dans
        le temps) : jamais dans le thread de détection."""
        if self._executor is not None:
            try:
                self._executor.submit(fn)
            except RuntimeError:
                pass
        else:
            fn()

    def _debounced(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            last = self._last_press_ts.get(key, 0.0)
            if (now - last) * 1000 < DEBOUNCE_MS:
                return False
            self._last_press_ts[key] = now
        return True

    def handle_press(self, event: ControlEvent) -> None:
        if not self._config.enabled or event.kind not in ("button", "hat"):
            return
        key = control_key(event.device_key, event.kind, event.index, event.direction)
        effect = self._config.bindings.get(key)
        if effect is None:
            return

        if effect.action == "clignoter_hold":
            with self._lock:
                if key in self._holding:
                    return  # "début" déjà en cours : un second est ignoré
                self._holding.add(key)
            self._send(effect.to_payload("clignoter_debut"))
            return

        if not self._debounced(key):
            return

        if effect.action == "sequence":
            self._run_background(lambda: self._run_sequence(effect))
        elif effect.action == "allumer_timer":
            self._run_background(lambda: self._run_timed_on(effect))
        else:
            self._send(effect.to_payload())

    def handle_release(self, event: ControlEvent) -> None:
        if not self._config.enabled or event.kind not in ("button", "hat"):
            return
        key = control_key(event.device_key, event.kind, event.index, event.direction)
        with self._lock:
            if key not in self._holding:
                return
            self._holding.discard(key)
        self._finish_hold(self._config.bindings.get(key))

    def _finish_hold(self, effect: LightEffect | None) -> None:
        self._send({"action": "clignoter_fin"})
        if effect is not None and effect.eteindre_fin:
            self._run_background(lambda: self._turn_off_after_delay(effect))

    def _turn_off_after_delay(self, effect: LightEffect) -> None:
        if not self._config.webhook_url:
            return
        time.sleep(FIN_OFF_DELAY_S)
        payload: dict[str, Any] = {"action": "eteindre"}
        if effect.lumieres:
            payload["lumieres"] = list(effect.lumieres)
        self._sender(self._config.webhook_url, payload)

    def test_effect(self, effect: LightEffect) -> None:
        """Bouton "Tester" de l'UI — hors anti-rebond et hors état "holding"."""
        if effect.action == "clignoter_hold":
            self._send(effect.to_payload("clignoter_debut"))
        elif effect.action == "sequence":
            self._run_background(lambda: self._run_sequence(effect))
        elif effect.action == "allumer_timer":
            self._run_background(lambda: self._run_timed_on(effect))
        else:
            self._send(effect.to_payload())

    def _run_timed_on(self, effect: LightEffect) -> None:
        """"Allumer pendant X secondes" : un "allumer" puis, après `duree`
        secondes, un "eteindre" sur les mêmes lumières — orchestré ici, le
        webhook HA ne connaît que allumer/eteindre (§ pas de nouvelle action
        côté serveur à inventer)."""
        if not self._config.webhook_url:
            return
        self._sender(self._config.webhook_url, effect.to_payload("allumer"))
        duree = effect.duree if effect.duree is not None else 5
        time.sleep(max(0.1, duree))
        fin_payload: dict[str, Any] = {"action": "eteindre"}
        if effect.lumieres:
            fin_payload["lumieres"] = list(effect.lumieres)
        self._sender(self._config.webhook_url, fin_payload)

    def _run_sequence(self, effect: LightEffect) -> None:
        """"Chenillard" : allume chaque lumière de `lumieres`, dans l'ordre,
        en éteignant la précédente au passage à la suivante — espacées de
        `vitesse` ms, comme les jalons d'un compte à rebours. Termine toutes
        lumières éteintes."""
        lights = effect.lumieres or []
        if not self._config.webhook_url or not lights:
            return
        interval_s = max(0.1, (effect.vitesse or 300) / 1000)
        for i, light in enumerate(lights):
            if i > 0:
                self._sender(self._config.webhook_url, {"action": "eteindre", "lumieres": [lights[i - 1]]})
            step_payload: dict[str, Any] = {"action": "allumer", "lumieres": [light]}
            if effect.couleur:
                step_payload["couleur"] = list(effect.couleur)
            if effect.luminosite is not None:
                step_payload["luminosite"] = effect.luminosite
            self._sender(self._config.webhook_url, step_payload)
            time.sleep(interval_s)
        self._sender(self._config.webhook_url, {"action": "eteindre", "lumieres": [lights[-1]]})

    def emergency_stop(self) -> None:
        """Fermeture de CLAVIS ou coupure de la synchro : termine tout
        clignotement "tant que j'appuie" resté actif."""
        with self._lock:
            holding = list(self._holding)
            self._holding.clear()
        for key in holding:
            self._finish_hold(self._config.bindings.get(key))

    def set_game_active(self, active: bool, game_name: str = "Star Citizen") -> None:
        if active == self._game_active:
            return
        self._game_active = active
        if not self._config.enabled:
            return
        if active:
            payload: dict[str, Any] = {"action": "jeu_debut", "jeu": game_name}
            if self._config.game_mode_couleur:
                payload["couleur"] = list(self._config.game_mode_couleur)
            if self._config.game_mode_luminosite is not None:
                payload["luminosite"] = self._config.game_mode_luminosite
            self._send(payload)
        else:
            self._send({"action": "jeu_fin"})

    def shutdown(self) -> None:
        self.emergency_stop()
        if self._executor is not None:
            self._executor.shutdown(wait=False)


def watch_game_process(
    bridge: HomeAssistantBridge,
    config: LightsConfig,
    stop_event: threading.Event,
    process_name: str = "StarCitizen.exe",
    interval_s: float = 7.0,
) -> None:
    """Bascule le mode jeu selon la présence du processus (§ "Mode jeu
    automatique"). Le bouton manuel de l'UI appelle `bridge.set_game_active`
    directement ; si l'auto-détection est active, le prochain passage ici
    re-synchronise sur l'état réel du processus (~7s de latence acceptée)."""
    import psutil

    while not stop_event.is_set():
        if config.game_mode_auto:
            try:
                running = any(
                    (p.info.get("name") or "").lower() == process_name.lower()
                    for p in psutil.process_iter(["name"])
                )
                bridge.set_game_active(running)
            except Exception as exc:
                print(f"[clavis lights] surveillance du jeu en erreur : {exc}")
        stop_event.wait(interval_s)
