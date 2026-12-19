"""Bus d'événements WebSocket localhost:8741 (§3, §12).

Pub/sub : chaque client connecté reçoit le JSON de chaque événement publié.
Consommé par `overlay/` (toasts), `web/` (client déporté, P3) et tout client
tiers — dont le widget CORSAIR iCUE / XENEON EDGE (`icue-widget/`), qui se
contente d'ouvrir `new WebSocket("ws://127.0.0.1:8741")` depuis son propre
contexte JS : aucun plugin iCUE dédié n'est nécessaire, le bus est un simple
serveur WebSocket local comme un autre.

Canal entrant minimal (recherche inverse tactile, §7.1 mode 4) : un client peut
envoyer une commande JSON, reçue par le callback `on_message` optionnel, qui
répond directement à CE client (pas de broadcast) via `reply()`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from websockets.asyncio.server import Server, ServerConnection, serve

from clavis.core.models import ResolvedEvent

OnMessage = Callable[[dict[str, Any], ServerConnection], Awaitable[None]]


class EventBus:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8741,
        on_message: OnMessage | None = None,
    ) -> None:
        self._host = host
        self._port = port
        self._clients: set[ServerConnection] = set()
        self._server: Server | None = None
        self._on_message = on_message

    async def start(self) -> None:
        self._server = await serve(self._handle_client, self._host, self._port)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle_client(self, ws: ServerConnection) -> None:
        self._clients.add(ws)
        try:
            async for message in ws:
                if self._on_message is None:
                    continue
                try:
                    payload = json.loads(message)
                except (TypeError, ValueError):
                    continue  # commande mal formée : ignorée, dégradation propre
                if isinstance(payload, dict):
                    await self._on_message(payload, ws)
        finally:
            self._clients.discard(ws)

    async def publish(self, event: ResolvedEvent) -> None:
        await self.publish_json(json.loads(event.model_dump_json()))

    async def publish_json(self, payload: dict[str, Any]) -> None:
        if not self._clients:
            return
        message = json.dumps(payload)
        await asyncio.gather(
            *(client.send(message) for client in list(self._clients)),
            return_exceptions=True,
        )

    @staticmethod
    async def reply(ws: ServerConnection, payload: dict[str, Any]) -> None:
        try:
            await ws.send(json.dumps(payload))
        except Exception:
            pass  # client déconnecté entre-temps : rien à faire
