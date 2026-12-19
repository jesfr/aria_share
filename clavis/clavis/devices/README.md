# Descripteurs de périphériques

Un fichier `<vid>_<pid>.json` par modèle de HOTAS connu (§7.3), au format :

```json
{
  "label": "VPC Constellation Alpha",
  "svg": "vpc_alpha.svg",
  "hotspots": [
    { "control": "btn1", "svg_id": "trigger_stage1", "label_anchor": [120, 340] },
    { "control": "hat1", "svg_id": "hat_top", "label_anchor": [210, 90] }
  ]
}
```

Les SVG sont des schémas **originaux** (silhouettes simplifiées), jamais des photos
ou des visuels constructeur. Prévu en P3, avec un device générique de repli (grille
numérotée) pour tout HOTAS non répertorié.
