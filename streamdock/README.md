# StarDeck pour StreamDock

Projet personnel **non officiel**, sans lien avec Cloud Imperium. Star Citizen® et StarDeck appartiennent à Cloud Imperium.

Plugin pour les StreamDock de Mirabox (N4, N4E, 293S…) qui lit la télémétrie officielle de Star Citizen sur `127.0.0.1` et reprend les fonctions du StarDeck.

## Installation

```powershell
python streamdock\install.py
```

Puis redémarrer StreamDock : les actions sont dans la catégorie **StarDeck**.

Dans le jeu, Options > Comms, FOIP, VR & Head Tracking :

- **Game Telemetry** : Yes
- **Game Telemetry Actions** : Yes (sans quoi les touches ne peuvent rien déclencher)
- **Game Telemetry Debug Info** : seulement pour les FPS et le réseau

La phrase de passe et le port (2942 par défaut) sont repris de `config.json` d'ARIA Share : rien à saisir dans StreamDock. Les champs n'apparaissent dans les réglages d'une action que si le jeu refuse la phrase.

## Molettes

Une action de molette se pose sur une des 4 molettes ; son écran est la zone du bandeau au-dessus. « Toucher » dépend de l'appareil : il n'a d'effet que si StreamDock le signale.

| Molette | Onglets | Tourner | Appuyer | Appui long | Toucher |
|---|---|---|---|---|---|
| Vaisseau | ALL, DEF, FUEL, ARMS | changer d'onglet | autre style, ou action choisie | retour à ALL | onglet suivant |
| Instruments | ALL, CAP, VITESSE, ALT, ATMO, G | changer d'onglet | autre style, ou action choisie | retour à ALL | onglet suivant |
| Mode maître | NAV / SCM | droite NAV, gauche SCM | mode suivant | | mode suivant |
| Navigation | LOC, QT | zoom sur les lieux ; en saut : temps, distance, vitesse | changer d'onglet | remise à zéro | onglet suivant |
| Pilote | PILOT, LAW, SEAT | nom ↔ échelle CrimeStat | changer d'onglet | remise à zéro | onglet suivant |
| Mission | MSN, OBJ | faire défiler l'objectif | changer d'onglet | remise à zéro | onglet suivant |
| Jeu | STATE, PERF, LOAD, NET | durée de la courbe | changer d'onglet | PERF : temps d'image ; sinon retour | PERF/NET : vider la courbe |

Un niveau critique ouvre son onglet sur la molette Vaisseau. Un saut quantique ouvre l'onglet QT de la molette Navigation. Un nouvel objectif reste 5 s à l'écran sur la molette Mission.

## Touches

Action de jeu, bascule d'état, voyant, jauge, état du vaisseau, boost, instrument de vol, mode maître, mode opérateur, saut quantique, navigation, pilote, mission, état du jeu.

Les actions dangereuses (éjection, autodestruction, sortie d'urgence, largage) demandent un appui de 1,5 s puis un relâchement. La même confirmation peut être activée sur une « Action de jeu ».

## Différences avec le StarDeck

- Pas de touche de changement de page : StreamDock a la sienne.
- Pas de raccourci clavier sur une touche : seules les actions du jeu sont proposées (l'action « raccourci » de StreamDock reste disponible).
- Les écrans sont redessinés, pas copiés.

## Icônes et licences

`install.py` copie sur ce PC les icônes du StarDeck officiel déjà installé. Leur licence les réserve aux versions officielles : elles ne sont ni dans ce dépôt ni à redistribuer. Sans StarDeck installé, les touches s'affichent en texte.

Le SDK de télémétrie est copié avec ses fichiers `LICENSE` et `NOTICE`. Ses règles sont respectées : une action ne part que d'un geste du joueur, jamais de l'affichage, et la télémétrie ne quitte pas le PC.

## Dépannage

Le journal `plugin.log`, dans le dossier du plugin, ne contient ni valeurs de jeu ni phrase de passe.
