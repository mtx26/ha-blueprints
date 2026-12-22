# ha-blueprints

[![Release](https://img.shields.io/github/v/release/mtx26/ha-blueprints)](https://github.com/mtx26/ha-blueprints/releases/latest)
[![CI](https://github.com/mtx26/ha-blueprints/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mtx26/ha-blueprints/actions/workflows/ci.yml?query=branch%3Amain)
[![Tested with Frigate 0.18](https://img.shields.io/badge/tested%20with%20Frigate-0.18-0A6CFF.svg)](https://frigate.video/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Home Assistant automation blueprints: for Frigate, an AI false alarm filter (BP1) and smart review notifications (BP2); and a daily routine reminder. Each one works alone.

- BP1, AI false alarm filter: [![Import BP1 into Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_false_positive_filter.yaml)
- BP2, smart notifications: [![Import BP2 into Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_smart_notifications.yaml)
- Daily routine: [![Import the daily routine into Home Assistant](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fdaily_routine.yaml)

| Blueprint | Role | Minimum Home Assistant | Package | Guide |
|---|---|---|---|---|
| [Frigate – AI false alarm filter (BP1)](blueprints/automation/frigate_false_positive_filter.yaml) | Marks or unmarks each Frigate object from the AI's JSON verdict, checks the write, then publishes `{prefix}/blueprints/objects/evaluated`. Writes the AI sentence in the camera's activity. Sends no notification. | 2025.4.0 | [`frigate_api.yaml`](examples/packages/frigate_api.yaml) | [BP1 guide](docs/bp1.en.md) |
| [Frigate – Smart notifications (BP2)](blueprints/automation/frigate_smart_notifications.yaml) | One notification per Frigate review and phone, following your rules (cameras, objects, presence, hours, priorities read in the AI answer). Optionally withdraws the false alarms that BP1 marks. | 2026.12.0 | [`frigate_smart_notifications.yaml`](examples/packages/frigate_smart_notifications.yaml) | [BP2 guide](docs/frigate_smart_notifications.en.md) |
| [Daily routine](blueprints/automation/daily_routine.yaml) | Reminds a routine kept as a to-do item on your phones, at a fixed time or after the wake-up time, while it is not ticked. The notification's Done button ticks it; it goes back to "to do" at midnight. | 2026.12.0 | none | [Daily routine guide](docs/daily_routine.en.md) |

Tested with Home Assistant 2026.12.2, Frigate 0.18.4, Frigate integration 5.16.0. Older versions are not tested, and BP2's tests simulate Frigate and its integration: see [what the tests do not cover](docs/testing.md#not-covered).

## Install

The daily routine needs no package: import it and create one automation per routine from it ([guide](docs/daily_routine.en.md)). For the Frigate blueprints:

You need the Frigate integration and MQTT in Home Assistant, on Frigate's broker.

1. Copy the blueprint's package into `config/packages/`, enable packages in `configuration.yaml` and set Frigate's internal address in the package. The guide gives the details.
2. Restart Home Assistant.
3. Click the blueprint's import button above. Or go to **Settings › Automations & scenes › Blueprints › Import blueprint** and paste the blueprint's URL.
4. Create an automation from the blueprint and pick your Frigate instance. For BP2, add a rule.

The form opens only the "Frigate" section (and BP2's rules). The other sections are collapsed: their defaults suit a Frigate instance left as installed.

## Update

Go to **Settings › Automations & scenes › Blueprints**, open the blueprint's menu and choose **Re-import blueprint**. Your automations keep their settings. When an update also needs a package change or an import order, its [release notes](https://github.com/mtx26/ha-blueprints/releases) say so.

## Documentation

- Guides: [BP1](docs/bp1.en.md), [BP2](docs/frigate_smart_notifications.en.md), [daily routine](docs/daily_routine.en.md)
- AI descriptions in Frigate: [docs/frigate-ai.md](docs/frigate-ai.md)
- Tests: [docs/testing.md](docs/testing.md)
- Software model (UML, 4+1 views): [docs/model/](docs/model/README.md)
- [Netvue Bridge](https://github.com/mtx26/netvue-bridge): local Home Assistant integration and RTSP bridge for Netvue cameras

## Support

Report bugs and ask questions in [GitHub issues](https://github.com/mtx26/ha-blueprints/issues).

## License

ha-blueprints is released under the [MIT License](LICENSE).
