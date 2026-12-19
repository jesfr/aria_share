# ARIA Share

Copilote vocal pour Star Citizen (Windows) : tu parles, ARIA répond, passe tes commandes, lit les prix sur tes captures d'écran et suit l'état de ton vaisseau par la **télémétrie officielle** du jeu.

**Projet de joueur, non officiel**, ni approuvé ni pris en charge par Roberts Space Industries ou Cloud Imperium. Gratuit, sans publicité. Réservé aux adultes (conditions du SDK).

## Installer (débutants)

1. Bouton vert **Code** > **Download ZIP**.
2. Clic droit sur le ZIP > **Propriétés** > **Débloquer** > OK, puis **Extraire tout** (par exemple dans `C:\ARIA-Share`).
3. Double-clic sur **`INSTALLER.bat`** et réponds aux questions. Python est installé si besoin.
4. Lance le raccourci **ARIA Share** du Bureau.

La suite (touche pour parler, clé gratuite, commandes, télémétrie, tes données, pannes) est dans **`NOTICE.html`** : ouvre-le d'un double-clic après l'extraction.

## Quelle IA ?

| Service | Prix | Ce qu'il faut |
|---|---|---|
| **Groq** (par défaut) | gratuit, environ 100 questions par jour | une clé à créer en 2 minutes |
| Claude, OpenAI, Mistral, Gemini, OpenRouter | facturé par le service | ta clé |
| Ollama | gratuit, sur ton PC | un PC puissant |
| Autre service compatible OpenAI | selon le service | son adresse |

Tout se règle dans **Paramètres > IA et clés**. Sans aucune clé, la reconnaissance vocale (sur le PC), les commandes et les alertes fonctionnent ; seules les questions à l'IA attendent une clé.

## Compris dans le dépôt

- **Widget Corsair Xeneon Edge d'ARIA** (`xeneon_widget/`).
- **[CLAVIS](clavis/README.md)** : affiche à quoi sert chaque bouton de ton HOTAS, à l'écran et sur le Xeneon Edge.
- **Plugin StreamDock** : voir [streamdock/README.md](streamdock/README.md).

L'installateur fabrique les fichiers `.icuewidget` à importer dans iCUE.

## Aide et confidentialité

Ouvre une « Issue » sur ce dépôt. N'y colle jamais de clé, de phrase secrète ni de journal complet. Le détail de ce qui quitte ton PC est dans `NOTICE.html`, partie « Tes données ».

<!-- DON PAYPAL : à activer en remplaçant TON_PSEUDO_PAYPAL et NOM_AFFICHÉ, puis en retirant ces marques de commentaire.

## Soutenir le projet

[![Faire un don avec PayPal](https://img.shields.io/badge/Faire%20un%20don-PayPal-0070ba?logo=paypal&logoColor=white)](https://paypal.me/TON_PSEUDO_PAYPAL)

Don libre et facultatif à **NOM_AFFICHÉ**, l'auteur d'ARIA Share, pour le développement de l'outil. Roberts Space Industries ne collecte pas ces dons et ne les cautionne pas. Un don ne donne aucun avantage : ni fonction, ni accès anticipé, ni assistance prioritaire.

-->

## Pour les développeurs

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
```

Les tests de CLAVIS se lancent depuis `clavis/`. Aucun test n'envoie de touche ni n'appelle un vrai service.

## Licences

Les fichiers de `core/telemetry/vendor/` viennent du SDK Star Citizen ; voir leurs `LICENSE` et `NOTICE`.

Les images de vaisseaux (`xeneon_widget/images/`) et les données du jeu (`game_data/`, `sc_all_actions.json`) sont issues de Star Citizen et restent la propriété de Cloud Imperium. Elles ne sont couvertes par aucune licence accordée par ce dépôt.
