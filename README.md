# ha-blueprints
Blueprints Home Assistant pour Frigate • Filtrage des faux positifs et notifications de revues

| Blueprint | Rôle | Guide |
|---|---|---|
| [BP1 — filtrage IA des faux positifs](blueprints/automation/frigate_false_positive_filter.yaml) | Marque ou démarque chaque objet Frigate d'après le verdict JSON de l'IA, vérifie, puis publie `{prefix}/blueprints/objects/evaluated` | [Français](docs/bp1.fr.md) · [English](docs/bp1.en.md) |

Tests : [`tests/README.md`](tests/README.md).
