# ha-blueprints
Blueprints Home Assistant pour Frigate • Filtrage des faux positifs et notifications de revues

| Blueprint | Rôle | Guide |
|---|---|---|
| [Frigate – AI false alarm filter (BP1)](blueprints/automation/frigate_false_positive_filter.yaml) | Marque ou démarque chaque objet Frigate d'après le verdict JSON de l'IA, vérifie, puis publie `{prefix}/blueprints/objects/evaluated` | [Français](docs/bp1.fr.md) · [English](docs/bp1.en.md) |
| [Frigate – Smart notifications (BP2)](blueprints/automation/frigate_smart_notifications.yaml) | Une notification par revue Frigate et par téléphone selon des règles (caméras, objets, présence, horaires, priorités lues dans la description IA) ; retrait des faux positifs marqués par BP1, facultatif | [Français](docs/frigate_smart_notifications.fr.md) · [English](docs/frigate_smart_notifications.en.md) |

Requis : Home Assistant 2025.4 ou plus récent pour BP1, 2026.12 ou plus récent pour BP2 ; intégration Frigate ; MQTT sur le broker de Frigate ; un paquet par blueprint : [`examples/packages/frigate_api.yaml`](examples/packages/frigate_api.yaml) pour BP1, [`examples/packages/frigate_smart_notifications.yaml`](examples/packages/frigate_smart_notifications.yaml) pour BP2. Chaque blueprint fonctionne seul. Commencer par le guide du blueprint voulu. Les formulaires des blueprints sont en anglais : seule la section « Frigate » (et les règles de BP2) est ouverte, le reste est replié avec des valeurs par défaut qui conviennent à une instance Frigate laissée telle qu'installée. Pourquoi il n'y a pas un seul champ Frigate : [réponse](docs/bp1.fr.md#pourquoi-pas-un-seul-champ-frigate-).

Mise à jour du 16/12/2026 (plus de lecture `review/event`, fin des 404 au journal) : réimporter BP2 et BP1, BP2 d'abord ou les deux ensemble. Seulement ensuite, et c'est facultatif, retirer `frigate_api_review` de `frigate_api.yaml` : un ancien BP1 s'arrêterait sans lui. Le garder ne gêne pas.

Tests : [`tests/README.md`](tests/README.md) (BP1), [`docs/frigate_smart_notifications-tests.md`](docs/frigate_smart_notifications-tests.md) (BP2).

## English

Home Assistant blueprints for Frigate: AI false positive filtering (BP1) and review notifications (BP2).

Requires Home Assistant 2025.4 or later for BP1, 2026.12 or later for BP2; the Frigate integration; MQTT on Frigate's broker; one package per blueprint: [`examples/packages/frigate_api.yaml`](examples/packages/frigate_api.yaml) for BP1, [`examples/packages/frigate_smart_notifications.yaml`](examples/packages/frigate_smart_notifications.yaml) for BP2. Each blueprint works alone. Start with the guide of the blueprint you want: [BP1](docs/bp1.en.md), [BP2](docs/frigate_smart_notifications.en.md). The forms open only the "Frigate" section (and BP2's rules); the rest is collapsed, with defaults that suit a Frigate instance left as installed ([why not a single Frigate field](docs/bp1.en.md#why-not-a-single-frigate-field)). Test reports are in French.

Update of 2026-12-16 (no more `review/event` reads, no more 404 in the log): re-import BP2 and BP1, BP2 first or both together. Only then, and optionally, remove `frigate_api_review` from `frigate_api.yaml`: an older BP1 would stop without it. Keeping it does no harm.
