"""Application overlay PySide6 (§7.1) — P1, vertical slice Star Citizen.

Le capteur RawInput tourne dans un thread dédié avec sa propre boucle asyncio
(cf. `clavis.core.capture.rawinput`, qui a elle-même DÉJÀ un thread Win32
message-only interne) ; les événements résolus traversent un signal Qt
(`_EventBridge`) pour rejoindre le thread Qt principal, seul autorisé à toucher
l'UI. Filtrage anti-spam des axes (§7.1) : les axes principaux (x, y, z — fonction
déjà connue, typiquement le manche/palonnier) ne déclenchent jamais de toast ; les
axes secondaires (rotx, roty, rotz, slider1, dial1 — peu utilisés, fonction à
découvrir) sont traités comme des boutons virtuels via `AxisActivationDetector` :
un seul toast par sortie de zone morte, jusqu'au retour au repos.

Pas de fenêtre principale : l'app vit en icône de plateau (system tray), avec un
menu pour choisir l'écran + le coin d'affichage (utile pour un écran secondaire
dédié au HOTAS, cf. §7.2) et pour changer de profil de jeu à chaud sans relancer
CLAVIS — la liste des profils est reconstruite à chaque ouverture du menu à partir
de ce qui est déposé dans `samples/<jeu>/` (`clavis.games.discover_profiles`).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMessageBox, QApplication, QMenu, QSystemTrayIcon

from clavis.core.bus import EventBus
from clavis.core.capture import build_backend
from clavis.core.models import Binding, ControlEvent, ControlRef, Profile
from clavis.core.normalize import control_code_for, normalize
from clavis.core.resolve import Resolver
from clavis.core.state import AxisActivationDetector, Debouncer
from clavis.custom_labels import CustomLabelStore
from clavis.game_import import import_game_exports
from clavis.games import DiscoveredProfile, discover_profiles, load_profile
from clavis.lights import HomeAssistantBridge, LightsConfig, watch_game_process
from clavis.overlay.toast import ANCHOR_LABELS, ANCHORS, LAYOUT_LABELS, LAYOUTS, ToastData, ToastManager
from clavis.settings import SettingsStore

_DEFAULT_LIBRARY_DIR = Path(__file__).resolve().parents[2] / "samples"
_DEFAULT_CUSTOM_LABELS_FILE = Path(__file__).resolve().parents[2] / "custom_labels.json"
_DEFAULT_SETTINGS_FILE = Path(__file__).resolve().parents[2] / "settings.json"
_DEFAULT_LIGHTS_FILE = Path(__file__).resolve().parents[2] / "lights.json"

# catégorie interne marquant un binding hors-jeu assigné à la main (§ "TeamSpeak,
# Discord, ARIA...") — affiché en rouge, distinct du gris "Non assigné".
OUTGAME_CATEGORY = "Outgame"

# axes principaux (§4.3) : fonction déjà connue (manche/palonnier), jamais toastés
_PRIMARY_AXES = {"x", "y", "z"}


class _EventBridge(QObject):
    binding_triggered = Signal(object, object)  # Binding, ControlEvent
    control_detected = Signal(object)  # ControlEvent — tout press bouton/hat, pour "Détecter un bouton"


class _OutputSettings:
    """Bascule indépendante écran / iCUE, lue par le thread de capture et
    modifiée par le thread Qt (menu du plateau). Affectation d'un bool = atomique
    sous le GIL, pas besoin de lock pour ce cas d'usage (cf. `_ActiveGame`)."""

    def __init__(self, screen_enabled: bool = True, icue_enabled: bool = True) -> None:
        self.screen_enabled = screen_enabled
        self.icue_enabled = icue_enabled
        self.icue_layout = "A"  # cf. icue-widget/scripts/main.js : appliqué au prochain événement publié


class _ActiveGame:
    """État mutable partagé : le thread de capture lit `resolver`/`device_labels`,
    le thread Qt les remplace intégralement au changement de profil. Remplacement
    de référence = atomique sous le GIL, pas besoin de lock pour ce cas d'usage."""

    def __init__(self, profile: Profile, source_file_name: str) -> None:
        self.profile = profile
        self.source_file_name = source_file_name
        self.resolver = Resolver()
        self.resolver.load_profile(profile)
        self.device_labels = {d.device_key: d.label for d in profile.devices.values()}

    def switch(self, profile: Profile, source_file_name: str) -> None:
        self.profile = profile
        self.source_file_name = source_file_name
        resolver = Resolver()
        resolver.load_profile(profile)
        self.resolver = resolver
        self.device_labels = {d.device_key: d.label for d in profile.devices.values()}


def _run_capture_loop(
    bridge: _EventBridge,
    active: _ActiveGame,
    outputs: _OutputSettings,
    backend_name: str,
    replay_file: str | None,
    replay_speed: float,
    bus_port: int | None,
    custom_labels_path: Path,
    lights: HomeAssistantBridge,
    lights_api_port: int | None,
) -> None:
    custom_labels = CustomLabelStore(custom_labels_path)

    async def handle_set_label(payload: dict, ws) -> None:
        """Assignation manuelle d'un libellé hors-jeu (bouton "+" du widget
        iCUE) : `{"cmd": "set_label", "device_key", "kind", "index", "direction",
        "text"}`. Un texte vide efface l'assignation (retour à "Non assigné")."""
        device_key = payload.get("device_key")
        kind = payload.get("kind")
        index = payload.get("index")
        direction = payload.get("direction")
        text = str(payload.get("text", "")).strip()
        if not device_key or kind not in ("button", "hat", "axis") or not isinstance(index, int):
            await EventBus.reply(ws, {"cmd": "set_label_result", "ok": False})
            return
        custom_labels.set(device_key, kind, index, direction, text)
        await EventBus.reply(ws, {"cmd": "set_label_result", "ok": True, "text": text})

    async def handle_search(payload: dict, ws) -> None:
        """Recherche inverse tactile (§7.1 mode 4) : le widget envoie
        `{"cmd": "search", "query": "..."}`, on répond avec les bindings du
        profil actif dont le libellé/id/catégorie contient la requête. Pas
        d'antisèche graphique en P1 : la réponse liste juste les correspondances
        (libellé, device, code) plutôt que de surligner un schéma."""
        if payload.get("cmd") != "search":
            return
        query = str(payload.get("query", "")).strip().lower()
        matches: list[dict] = []
        if query:
            for binding in active.profile.bindings:
                haystack = f"{binding.label} {binding.action_id} {binding.category}".lower()
                if query not in haystack:
                    continue
                matches.append(
                    {
                        "label": binding.label,
                        "category": binding.category,
                        "control_code": control_code_for(
                            binding.control.kind, binding.control.index, binding.control.direction
                        ),
                        "device_label": active.device_labels.get(
                            binding.control.device_key, binding.control.device_key
                        ),
                    }
                )
                if len(matches) >= 8:
                    break
        await EventBus.reply(ws, {"cmd": "search_result", "query": query, "matches": matches})

    async def handle_bus_command(payload: dict, ws) -> None:
        cmd = payload.get("cmd")
        if cmd == "search":
            await handle_search(payload, ws)
        elif cmd == "set_label":
            await handle_set_label(payload, ws)

    async def run() -> None:
        backend = build_backend(backend_name, replay_file=replay_file, speed=replay_speed)
        debouncer = Debouncer()
        axis_detector = AxisActivationDetector()

        bus: EventBus | None = None
        if bus_port is not None:
            bus = EventBus(port=bus_port, on_message=handle_bus_command)
            try:
                await bus.start()
                print(f"[clavis overlay] bus WebSocket sur ws://127.0.0.1:{bus_port} "
                      f"(consommé par le widget XENEON EDGE, icue-widget/)")
            except OSError as exc:
                print(f"[clavis overlay] bus WebSocket indisponible sur le port {bus_port} ({exc}) — désactivé")
                bus = None

        lights_api_server = None
        if lights_api_port is not None:
            import socket as _socket

            import uvicorn

            from clavis.lights_api import build_lights_api

            # sonde de port à part : uvicorn appelle sys.exit() en interne sur un
            # échec de bind, ce qui tuerait tout le processus CLAVIS — on vérifie
            # nous-mêmes avant de le laisser démarrer (petite fenêtre de course
            # acceptable pour cette fonctionnalité annexe).
            try:
                probe = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
                probe.bind(("127.0.0.1", lights_api_port))
                probe.close()
            except OSError as exc:
                print(f"[clavis overlay] API lumières indisponible sur le port {lights_api_port} ({exc}) — désactivée")
            else:
                lights_api_app = build_lights_api(lights.config, lights)
                lights_api_config = uvicorn.Config(
                    lights_api_app, host="127.0.0.1", port=lights_api_port, log_level="warning",
                    log_config=None,   # sans console (pythonw), la config de journal d'uvicorn plante
                )
                lights_api_server = uvicorn.Server(lights_api_config)
                asyncio.ensure_future(lights_api_server.serve())
                print(
                    f"[clavis overlay] API lumières sur http://127.0.0.1:{lights_api_port} "
                    f"(POST /trigger/<clé> ou /fire — pour Stream Deck, cf. clavis/lights_api.py)"
                )

        try:
            async for hid_event in backend.events():
                control_event = normalize(hid_event)
                if not debouncer.should_emit(control_event, value=hid_event.value):
                    continue

                if control_event.kind == "axis":
                    if control_event.code in _PRIMARY_AXES:
                        continue  # fonction déjà connue (§1) : jamais de toast
                    if not axis_detector.should_trigger(
                        control_event.device_key,
                        control_event.code,
                        hid_event.value,
                        hid_event.value_min,
                        hid_event.value_max,
                    ):
                        continue  # toujours dans la zone morte, ou déjà engagé
                else:
                    # bouton/hat : les lumières réagissent aux deux fronts (le
                    # relâchement termine un "clignoter tant que j'appuie") —
                    # indépendamment du toast/bus qui ne réagit qu'au press (§1).
                    if control_event.pressed:
                        lights.handle_press(control_event)
                        bridge.control_detected.emit(control_event)
                    else:
                        lights.handle_release(control_event)
                        continue  # révélation au press uniquement (§1)

                bindings = active.resolver.resolve(control_event)
                if not bindings:
                    # aucun binding côté jeu : on regarde d'abord si l'utilisateur a
                    # assigné manuellement une fonction hors-jeu (TeamSpeak, Discord,
                    # ARIA... — bouton "+" du widget iCUE) avant de retomber sur "non
                    # assigné", plutôt que de rester silencieux.
                    custom_label = custom_labels.get(
                        control_event.device_key, control_event.kind, control_event.index, control_event.direction
                    )
                    bindings = [
                        Binding(
                            control=ControlRef(
                                device_key=control_event.device_key,
                                kind=control_event.kind,
                                index=control_event.index,
                                direction=control_event.direction,
                            ),
                            action_id="",
                            label=custom_label or "Non assigné",
                            category=OUTGAME_CATEGORY if custom_label else "",
                            source="user",
                        )
                    ]

                for binding in bindings:
                    if outputs.screen_enabled:
                        bridge.binding_triggered.emit(binding, control_event)

                if bus is not None and outputs.icue_enabled:
                    # Un seul message par appui physique, avec la liste des
                    # bindings qui matchent CE contrôle (souvent 1, parfois 2 —
                    # ex. appui court + maintien sur le même bouton, non distingués
                    # en P1). Le widget empile visuellement s'il y en a plusieurs
                    # dans le même message ; des appuis séparés = des messages
                    # séparés, jamais empilés.
                    await bus.publish_json(
                        {
                            "ts": control_event.ts,
                            "game": active.profile.game_id,
                            "control_code": control_event.code,
                            "device_key": control_event.device_key,
                            "device_label": active.device_labels.get(
                                control_event.device_key, control_event.device_key
                            ),
                            # champs bruts du contrôle physique : nécessaires pour
                            # renvoyer un "set_label" cohérent depuis le widget.
                            "kind": control_event.kind,
                            "index": control_event.index,
                            "direction": control_event.direction,
                            "layout": outputs.icue_layout,
                            "matches": [
                                {
                                    "action_id": binding.action_id,
                                    "label": binding.label,
                                    "category": binding.category,
                                    "unbound": not binding.action_id and binding.category != OUTGAME_CATEGORY,
                                    "outgame": binding.category == OUTGAME_CATEGORY,
                                }
                                for binding in bindings
                            ],
                        }
                    )
        finally:
            if bus is not None:
                await bus.stop()
            if lights_api_server is not None:
                lights_api_server.should_exit = True
            await backend.close()

    asyncio.run(run())


def _make_tray_icon() -> QIcon:
    """Icône générée en code (pas d'asset externe requis)."""
    size = 64
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor("#5B8CFF"))
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(2, 2, size - 4, size - 4, 16, 16)
    painter.setPen(QColor("#0F1115"))
    painter.setFont(QFont("Segoe UI", 30, QFont.Bold))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "C")
    painter.end()
    return QIcon(pixmap)


class _TrayController:
    def __init__(
        self,
        app: QApplication,
        manager: ToastManager,
        active: _ActiveGame,
        outputs: _OutputSettings,
        library_dir: Path,
        settings: SettingsStore,
        lights: HomeAssistantBridge,
        lights_config: LightsConfig,
        event_bridge: _EventBridge,
        on_profile_changed,
    ) -> None:
        self._app = app
        self._manager = manager
        self._active = active
        self._outputs = outputs
        self._library_dir = library_dir
        self._settings = settings
        self._lights = lights
        self._lights_config = lights_config
        self._event_bridge = event_bridge
        self._on_profile_changed = on_profile_changed
        self._lights_dialog = None

        self.tray = QSystemTrayIcon(_make_tray_icon(), app)
        self.tray.setToolTip(f"CLAVIS — {active.profile.profile_name}")

        self.menu = QMenu()
        self._build_outputs_menu()
        self._build_appearance_menu()
        self._build_screen_menu()
        self._build_position_menu()
        self.profile_menu = self.menu.addMenu("Profil")
        self.profile_menu.aboutToShow.connect(self._rebuild_profile_menu)

        self.menu.addSeparator()
        lights_action = QAction("Lumières…", self.menu)
        lights_action.triggered.connect(self._open_lights_dialog)
        self.menu.addAction(lights_action)

        self.menu.addSeparator()
        quit_action = QAction("Quitter", self.menu)
        quit_action.triggered.connect(app.quit)
        self.menu.addAction(quit_action)

        self.tray.setContextMenu(self.menu)
        self.tray.show()

    def _build_outputs_menu(self) -> None:
        """Bascule indépendante écran / iCUE — utile quand les deux sont
        disponibles mais qu'on ne veut afficher que sur l'un des deux."""
        outputs_menu = self.menu.addMenu("Sorties")

        def _set_screen_enabled(checked: bool) -> None:
            self._outputs.screen_enabled = checked
            self._settings.set("screen_enabled", checked)

        def _set_icue_enabled(checked: bool) -> None:
            self._outputs.icue_enabled = checked
            self._settings.set("icue_enabled", checked)

        screen_action = QAction("Écran (toasts)", outputs_menu, checkable=True)
        screen_action.setChecked(self._outputs.screen_enabled)
        screen_action.toggled.connect(_set_screen_enabled)
        outputs_menu.addAction(screen_action)

        icue_action = QAction("iCUE (XENEON EDGE)", outputs_menu, checkable=True)
        icue_action.setChecked(self._outputs.icue_enabled)
        icue_action.toggled.connect(_set_icue_enabled)
        outputs_menu.addAction(icue_action)

    def _build_appearance_menu(self) -> None:
        """Menu Apparence : 3 mises en page (A/B/C), une bascule par sortie —
        l'écran s'applique immédiatement (rendu local), iCUE s'applique au
        prochain événement publié sur le bus (le widget lit `layout` sur chaque
        message, pas de canal de contrôle instantané séparé)."""
        appearance_menu = self.menu.addMenu("Apparence")

        screen_layout_menu = appearance_menu.addMenu("Écran")
        screen_group = QActionGroup(screen_layout_menu)
        screen_group.setExclusive(True)
        for layout in LAYOUTS:
            action = QAction(LAYOUT_LABELS[layout], screen_layout_menu, checkable=True)
            action.setChecked(layout == self._manager.layout)

            def _set_screen_layout(_checked: bool, l: str = layout) -> None:
                self._manager.set_layout(l)
                self._settings.set("screen_layout", l)

            action.triggered.connect(_set_screen_layout)
            screen_group.addAction(action)
            screen_layout_menu.addAction(action)

        icue_layout_menu = appearance_menu.addMenu("iCUE")
        icue_group = QActionGroup(icue_layout_menu)
        icue_group.setExclusive(True)
        for layout in LAYOUTS:
            action = QAction(LAYOUT_LABELS[layout], icue_layout_menu, checkable=True)
            action.setChecked(layout == self._outputs.icue_layout)

            def _set_icue_layout(_checked: bool, l: str = layout) -> None:
                self._outputs.icue_layout = l
                self._settings.set("icue_layout", l)

            action.triggered.connect(_set_icue_layout)
            icue_group.addAction(action)
            icue_layout_menu.addAction(action)

    def _build_screen_menu(self) -> None:
        screen_menu = self.menu.addMenu("Écran")
        group = QActionGroup(screen_menu)
        group.setExclusive(True)
        for screen in self._app.screens():
            label = f"{screen.name()} ({screen.geometry().width()}×{screen.geometry().height()})"
            action = QAction(label, screen_menu, checkable=True)
            action.setChecked(screen is self._manager.screen)

            def _set_screen(_checked: bool, s=screen) -> None:
                self._manager.set_screen(s)
                self._settings.set("screen_name", s.name())

            action.triggered.connect(_set_screen)
            group.addAction(action)
            screen_menu.addAction(action)

    def _build_position_menu(self) -> None:
        position_menu = self.menu.addMenu("Position")
        group = QActionGroup(position_menu)
        group.setExclusive(True)
        for anchor in ANCHORS:
            action = QAction(ANCHOR_LABELS[anchor], position_menu, checkable=True)
            action.setChecked(anchor == self._manager.anchor)

            def _set_anchor(_checked: bool, a: str = anchor) -> None:
                self._manager.set_anchor(a)
                self._settings.set("anchor", a)

            action.triggered.connect(_set_anchor)
            group.addAction(action)
            position_menu.addAction(action)

    def _rebuild_profile_menu(self) -> None:
        self.profile_menu.clear()
        discovered = discover_profiles(self._library_dir)
        if not discovered:
            empty = QAction(f"Aucun profil dans {self._library_dir}", self.profile_menu)
            empty.setEnabled(False)
            self.profile_menu.addAction(empty)
            return

        by_game: dict[str, list[DiscoveredProfile]] = {}
        for entry in discovered:
            by_game.setdefault(entry.game.label, []).append(entry)

        for game_label, entries in by_game.items():
            submenu = self.profile_menu.addMenu(game_label)
            for entry in entries:
                action = QAction(entry.path.stem, submenu)
                is_current = (
                    entry.game.game_id == self._active.profile.game_id
                    and entry.path.name == self._active.source_file_name
                )
                action.setCheckable(True)
                action.setChecked(is_current)
                if not entry.game.implemented:
                    action.setEnabled(False)
                    action.setText(f"{entry.path.stem} (parser non disponible)")
                else:
                    action.triggered.connect(lambda _checked, e=entry: self._switch_to(e))
                submenu.addAction(action)

    def _switch_to(self, entry: DiscoveredProfile) -> None:
        profile = load_profile(entry)
        self._active.switch(profile, entry.path.name)
        self.tray.setToolTip(f"CLAVIS — {profile.profile_name}")
        self._settings.set("profile", {"game_id": entry.game.game_id, "file_name": entry.path.name})
        self._on_profile_changed(profile)

    def _open_lights_dialog(self) -> None:
        from clavis.overlay.lights_dialog import LightsDialog

        if self._lights_dialog is None:
            self._lights_dialog = LightsDialog(
                self._lights_config, self._lights, self._event_bridge, self._active
            )
        self._lights_dialog.show()
        self._lights_dialog.raise_()
        self._lights_dialog.activateWindow()


def main() -> None:
    parser = argparse.ArgumentParser(prog="clavis-overlay", description="CLAVIS — overlay (P1, Star Citizen)")
    parser.add_argument("--profile", help="Export XML de bindings à charger au démarrage (sinon : auto)")
    parser.add_argument(
        "--library-dir",
        default=str(_DEFAULT_LIBRARY_DIR),
        help="Dossier contenant un sous-dossier par jeu (défaut : samples/)",
    )
    parser.add_argument("--backend", choices=["rawinput", "sdl", "replay"], default="rawinput")
    parser.add_argument("--replay-file")
    parser.add_argument("--replay-speed", type=float, default=1.0)
    parser.add_argument("--toast-ttl-ms", type=int, default=2500)
    parser.add_argument("--hide-from-capture", action="store_true")
    parser.add_argument("--anchor", choices=ANCHORS, default="bottom-right")
    parser.add_argument(
        "--bus-port",
        type=int,
        default=8741,
        help="Port du bus WebSocket local (consommé par icue-widget/ notamment) — cf. config.example.yaml bus.port",
    )
    parser.add_argument("--no-bus", action="store_true", help="Désactive le bus WebSocket")
    parser.add_argument(
        "--custom-labels-file",
        default=str(_DEFAULT_CUSTOM_LABELS_FILE),
        help="Fichier JSON des libellés hors-jeu assignés à la main (défaut : custom_labels.json)",
    )
    parser.add_argument(
        "--settings-file",
        default=str(_DEFAULT_SETTINGS_FILE),
        help="Fichier JSON des réglages interactifs restaurés entre deux sessions (défaut : settings.json)",
    )
    parser.add_argument(
        "--lights-file",
        default=str(_DEFAULT_LIGHTS_FILE),
        help="Fichier JSON du pont lumières Home Assistant (webhook + associations, défaut : lights.json)",
    )
    parser.add_argument(
        "--lights-api-port",
        type=int,
        default=8742,
        help="Port de l'API HTTP locale pour déclencher un effet lumineux (Stream Deck, etc.)",
    )
    parser.add_argument("--no-lights-api", action="store_true", help="Désactive l'API HTTP lumières")
    args = parser.parse_args()

    library_dir = Path(args.library_dir)
    settings = SettingsStore(Path(args.settings_file))

    if args.profile:
        # override explicite en ligne de commande : prioritaire sur le réglage sauvegardé
        initial_path = Path(args.profile)
        from clavis.parsers import star_citizen

        profile = star_citizen.load(initial_path)
    else:
        if library_dir == _DEFAULT_LIBRARY_DIR:
            import_game_exports(library_dir / "star_citizen")
        discovered = discover_profiles(library_dir)
        implemented = [d for d in discovered if d.game.implemented]
        if not implemented:
            # lancé sans console : le message doit s'afficher à l'écran
            app = QApplication(sys.argv)
            QMessageBox.information(
                None,
                "CLAVIS — profil de commandes manquant",
                "Dans Star Citizen : Options > Personnalisation des touches > profils de contrôle > "
                "Exporter.\n\nPuis relance CLAVIS, qui le récupère tout seul.\n\nSi le jeu est rangé "
                f"à un endroit inhabituel, copie le fichier XML exporté dans :\n{library_dir / 'star_citizen'}",
            )
            sys.exit(1)

        saved_profile = settings.get("profile")
        chosen = max(implemented, key=lambda d: d.path.stat().st_mtime)   # le dernier exporté
        if isinstance(saved_profile, dict):
            match = next(
                (
                    d
                    for d in implemented
                    if d.game.game_id == saved_profile.get("game_id")
                    and d.path.name == saved_profile.get("file_name")
                ),
                None,
            )
            if match is not None:
                chosen = match

        initial_path = chosen.path
        profile = load_profile(chosen)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # app "plateau" : pas de fenêtre principale persistante

    saved_screen_name = settings.get("screen_name")
    restored_screen = next((s for s in app.screens() if s.name() == saved_screen_name), None)

    active = _ActiveGame(profile, initial_path.name)
    outputs = _OutputSettings(
        screen_enabled=settings.get("screen_enabled", True),
        icue_enabled=settings.get("icue_enabled", True),
    )
    outputs.icue_layout = settings.get("icue_layout", "A")
    manager = ToastManager(
        ttl_ms=args.toast_ttl_ms,
        hide_from_capture=args.hide_from_capture,
        anchor=settings.get("anchor", args.anchor),
        layout=settings.get("screen_layout", "A"),
        screen=restored_screen,
    )
    bridge = _EventBridge()

    lights_config = LightsConfig(Path(args.lights_file))
    lights = HomeAssistantBridge(lights_config)
    lights_stop_event = threading.Event()
    lights_watcher_thread = threading.Thread(
        target=watch_game_process,
        args=(lights, lights_config, lights_stop_event),
        daemon=True,
        name="clavis-lights-game-watch",
    )
    lights_watcher_thread.start()

    def on_quit() -> None:
        lights_stop_event.set()
        lights.shutdown()

    app.aboutToQuit.connect(on_quit)

    def on_binding(binding: Binding, control_event: ControlEvent) -> None:
        manager.show(
            ToastData(
                label=binding.label,
                category=binding.category,
                control_code=control_event.code,
                device_label=active.device_labels.get(control_event.device_key, control_event.device_key),
                unbound=not binding.action_id and binding.category != OUTGAME_CATEGORY,
                outgame=binding.category == OUTGAME_CATEGORY,
            )
        )

    bridge.binding_triggered.connect(on_binding)

    def on_profile_changed(new_profile: Profile) -> None:
        print(f"[clavis overlay] profil changé : {new_profile.profile_name!r} ({len(new_profile.bindings)} bindings)")

    _TrayController(app, manager, active, outputs, library_dir, settings, lights, lights_config, bridge, on_profile_changed)

    thread = threading.Thread(
        target=_run_capture_loop,
        args=(
            bridge,
            active,
            outputs,
            args.backend,
            args.replay_file,
            args.replay_speed,
            None if args.no_bus else args.bus_port,
            Path(args.custom_labels_file),
            lights,
            None if args.no_lights_api else args.lights_api_port,
        ),
        daemon=True,
    )
    thread.start()

    print(
        f"[clavis overlay] profil={profile.profile_name!r} "
        f"({len(profile.bindings)} bindings, {len(profile.devices)} devices) — backend={args.backend}"
    )
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
