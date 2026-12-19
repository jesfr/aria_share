# Assistant de calibration

Prévu en P3 (§7.4). Au premier lancement et à chaque nouveau device :

1. Énumérer les périphériques HID détectés.
2. « Appuyez sur un bouton du périphérique à identifier. » → association device
   physique ↔ `device_key`.
3. Association `device_key` ↔ instance déclarée dans le jeu (`js1`, GUID DCS…),
   déduite du profil parsé et confirmée par un appui test.
4. Optionnel : parcours guidé bouton par bouton pour construire le mapping
   hotspots d'un device inconnu, exportable pour contribution.

Le mapping persisté ici remplacera le fallback `vendor_product` de
`clavis/core/normalize.py`, qui ne distingue pas deux devices identiques (deux
T16000M par exemple — problème connu, §4.4).
