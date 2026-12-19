"""Pont ARIA / AUXILIA (§12) — prévu en P4, désactivé par défaut (`bridge.enabled: false`).

Découplage strict : CLAVIS fonctionne seul sans ce module.

- Sortant : publication des `ResolvedEvent` sur le bus, topic `input.hotas.*`.
- Entrant : `{"cmd": "highlight", "query": "train d'atterrissage"}` → ouverture de
  l'antisèche et surlignage du contrôle correspondant.

Le protocole exact doit être aligné sur l'implémentation réelle du bus ARIA avant
de coder quoi que ce soit ici (§15, question ouverte n°5 — ne pas inventer).
"""

from __future__ import annotations
