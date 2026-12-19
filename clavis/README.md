# CLAVIS — à quoi sert ce bouton ?

Appuie sur un bouton de ton HOTAS ou de ton joystick : CLAVIS affiche à quoi il
sert dans Star Citizen, à l'écran ou sur un Corsair Xeneon Edge.

CLAVIS **lit seulement** : il n'envoie aucune touche au jeu, ne le modifie pas
et ne s'y accroche pas.

## Utiliser

1. Installe avec `INSTALLER.bat` à la racine du dossier, en répondant « o » pour CLAVIS.
2. Dans Star Citizen : Options > Personnalisation des touches > profils de
   contrôle > **Exporter**.
3. Double-clique sur `Lancer CLAVIS.bat` : une icône apparaît près de l'horloge.
4. Joue en mode fenêtré sans bordure (le plein écran exclusif cache l'affichage).

`Arreter CLAVIS.bat` le ferme.

## Widget Xeneon Edge

Importe `clavis-hotas-share.icuewidget` (à la racine du dossier) dans iCUE.
CLAVIS doit tourner sur le PC. Port utilisé : 8741.

## Lumières (facultatif)

Le menu de l'icône permet de relier un bouton à Home Assistant avec l'adresse de
ton propre webhook. Elle reste dans `lights.json`, sur ton PC.
