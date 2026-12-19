# ARIA v2

Copilote vocal pour Star Citizen : overlay, voix, IA, prix lus sur les captures d'écran, et état du vaisseau par la **télémétrie officielle** du jeu.

Projet **non officiel**, ni approuvé ni pris en charge par Roberts Space Industries ou Cloud Imperium. Usage personnel et gratuit. Réservé aux adultes (conditions du SDK).

## Installer et lancer

Windows, avec Python 3.12.

1. `python -m pip install -r requirements.txt`
2. Lancer `ARIA.bat`. Les lanceurs cherchent Python dans `C:\Python312\` : adaptez le chemin si le vôtre est ailleurs.
3. Au premier lancement, ARIA ouvre **Paramètres > Avancé** : collez votre clé Anthropic et votre clé Groq, puis « Enregistrer les clés ».

Les clés sont écrites dans le fichier `.env` de ce dossier, qui n'est jamais versionné. On peut aussi créer ce fichier à la main avec `ANTHROPIC_API_KEY=` et `GROQ_API_KEY=`. L'utilisation de ces deux services est facturée par leurs éditeurs.

## Activer la télémétrie

1. En jeu : Options > Comms, FOIP, VR & Head Tracking > « Game Telemetry » = Yes
2. Copier « Game Telemetry Passphrase »
3. Dans ARIA : Paramètres > Télémétrie, coller la phrase, puis « Tester »

Les données de télémétrie et la phrase de passe restent sur ce PC.

## Compléments

- **Écran Corsair Xeneon Edge** : `python package_widget.py` fabrique `aria-dashboard.icuewidget`, à importer dans iCUE. Activer le pont dans Paramètres > Intégrations et coller le jeton dans le widget.
- **StreamDock** : voir [streamdock/README.md](streamdock/README.md).

## Licences

Les fichiers de `core/telemetry/vendor/` viennent du SDK Star Citizen ; voir leurs `LICENSE` et `NOTICE`.

Les images de vaisseaux (`xeneon_widget/images/`) et les données du jeu (`game_data/`, `sc_all_actions.json`) sont issues de Star Citizen et restent la propriété de Cloud Imperium. Elles ne sont couvertes par aucune licence accordée par ce dépôt.
