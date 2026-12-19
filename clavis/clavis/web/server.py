"""Client web déporté (§7.2) — prévu en P3.

Sert le même contenu que l'overlay natif sur `http://<ip-pc>:8741/`, en lecture
seule via WebSocket (`clavis.core.bus`). Cible : écran secondaire sur le LAN
(ex. tablette posée à côté du HOTAS). Traité comme un client de première classe,
pas un bonus.
"""

from __future__ import annotations
