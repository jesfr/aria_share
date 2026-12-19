"""API HTTP locale (boucle127.0.0.1 seulement) pour déclencher un effet lumineux
depuis l'extérieur de CLAVIS — pensée pour Stream Deck (physique ou virtuel) via
un plugin générique "HTTP Request" (gratuit, existant sur le market Elgato,
aucun code à écrire côté Stream Deck).

Deux façons de déclencher :
- `POST /trigger/{key}` — rejoue un effet déjà configuré dans CLAVIS (associé à
  un bouton HOTAS ou créé à la main), identifié par sa clé interne (voir
  `GET /bindings` pour la liste).
- `POST /fire` — envoie un effet ad-hoc (même format que les associations),
  sans avoir besoin de le configurer dans CLAVIS au préalable.

N'écoute que sur 127.0.0.1 : mêmes garanties que le bus WebSocket (`core/bus.py`),
pas exposé sur le réseau, pas de jeton nécessaire.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from clavis.lights import ACTIONS, HomeAssistantBridge, LightEffect, LightsConfig


class FireRequest(BaseModel):
    action: str
    couleur: list[int] | None = None
    luminosite: int | None = None
    fois: int | None = None
    vitesse: int | None = None
    lumieres: list[str] | None = None


def build_lights_api(config: LightsConfig, bridge: HomeAssistantBridge) -> FastAPI:
    app = FastAPI(title="CLAVIS lights API", docs_url=None, redoc_url=None)

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "enabled": config.enabled}

    @app.get("/bindings")
    def list_bindings() -> list[dict]:
        return [
            {"key": key, "action": effect.action, "couleur": effect.couleur}
            for key, effect in config.bindings.items()
        ]

    @app.post("/trigger/{key}")
    def trigger(key: str) -> dict:
        effect = config.bindings.get(key)
        if effect is None:
            raise HTTPException(status_code=404, detail=f"Aucune association pour la clé {key!r}")
        bridge.test_effect(effect)
        return {"ok": True, "key": key, "action": effect.action}

    @app.post("/fire")
    def fire(request: FireRequest) -> dict:
        if request.action not in ACTIONS:
            raise HTTPException(status_code=400, detail=f"action inconnue : {request.action!r} (attendu {ACTIONS})")
        effect = LightEffect(**request.model_dump())
        bridge.test_effect(effect)
        return {"ok": True, "action": effect.action}

    return app
