# ha-blueprints
Blueprints Home Assistant pour Frigate • Filtrage des faux positifs et notifications de revues

| Blueprint | Rôle | Guide |
|---|---|---|
| [BP1 — filtrage IA des faux positifs](blueprints/automation/frigate_false_positive_filter.yaml) | Marque ou démarque chaque objet Frigate d'après le verdict JSON de l'IA, vérifie, puis publie `{prefix}/blueprints/objects/evaluated` | [Français](docs/bp1.fr.md) · [English](docs/bp1.en.md) |
| [BP2 — notifications intelligentes](blueprints/automation/frigate_smart_notifications.yaml) | Une notification par revue Frigate et par téléphone selon des règles (caméras, objets, présence, horaires, priorités lues dans la description IA) ; retrait des faux positifs marqués par BP1, facultatif | [Français](docs/frigate_smart_notifications.fr.md) · [English](docs/frigate_smart_notifications.en.md) |

Prérequis : [`examples/packages/frigate_api.yaml`](examples/packages/frigate_api.yaml), partagé par les deux blueprints ; BP2 ajoute [`examples/packages/frigate_smart_notifications.yaml`](examples/packages/frigate_smart_notifications.yaml). Chaque blueprint fonctionne seul.

Tests : [`tests/README.md`](tests/README.md) (BP1), [`docs/frigate_smart_notifications-tests.md`](docs/frigate_smart_notifications-tests.md) (BP2).
