# CLAVIS HOTAS — widget iCUE / XENEON EDGE

Affiche en direct, sur un écran CORSAIR XENEON EDGE (ou tout autre appareil iCUE
supportant les widgets `dashboard_lcd`), l'action liée au dernier bouton HOTAS
actionné — même contenu que le toast de l'overlay desktop, en synchronisation
via le bus WebSocket local de CLAVIS (`ws://127.0.0.1:8741` par défaut).

Aucun plugin iCUE particulier n'est nécessaire : un widget iCUE est une page web
(HTML/CSS/JS) comme une autre, ce widget se contente d'ouvrir une connexion
WebSocket vers `clavis.core.bus.EventBus`, démarré automatiquement par
`clavis-overlay` (voir `clavis/overlay/app.py`).

## Installation

1. Lance l'overlay CLAVIS (`Lancer CLAVIS.bat`, ou `python -m clavis.overlay.app`)
   — le bus WebSocket démarre avec lui.
2. Dans iCUE, ouvre le panneau des widgets et importe `dist/clavis-hotas.icuewidget`.
3. Place le widget sur ton XENEON EDGE.

## Réglages du widget

- **Bus port** — doit correspondre au port du bus CLAVIS (`8741` par défaut,
  `--bus-port` sur `clavis-overlay`).
- **Show device name** — affiche le nom du périphérique HOTAS en sous-titre.
- **Display duration** — durée avant que le dernier événement s'estompe (le
  widget reste affiché mais grisé, pas de retour à un écran vide).
- **Transparency** — transparence du fond de la carte.

## Régénérer le paquet après une modification

```bash
icuewidget validate icue-widget
icuewidget package icue-widget --output icue-widget/dist/clavis-hotas.icuewidget
```

(CLI officiel CORSAIR : `npm install -g icuewidget-cli`.)

## Limite connue

La connexion réseau des widgets iCUE vers `localhost` n'est pas documentée
explicitement par CORSAIR/Elgato (voir `docs.elgato.com/icue/widgets/`) — son
fonctionnement a été déduit d'un projet communautaire (SilverFuel/xeneon-widgets)
qui utilise le même schéma (app tierce locale + widget qui s'y connecte). **À
valider en conditions réelles sur le matériel.**
