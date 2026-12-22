# Architectural model

Development view (the repository's modules and their dependencies) and
physical view (where they run). Model index: [README](README.md).

## Components

A blueprint is imported into Home Assistant; a package is copied into its
`config/packages/`, because a blueprint can create no `rest_command`,
sensor or script.

```mermaid
---
title: Blueprints, packages and their dependencies
---
flowchart LR
    subgraph bp["blueprints/automation"]
        BP1["«blueprint»<br>frigate_false_positive_filter.yaml (BP1)"]
        BP2["«blueprint»<br>frigate_smart_notifications.yaml (BP2)"]
        DR["«blueprint»<br>daily_routine.yaml"]
    end
    subgraph pk["examples/packages"]
        P1["«package»<br>frigate_api.yaml<br>2 rest_command"]
        P2["«package»<br>frigate_smart_notifications.yaml<br>3 rest_command, 2 scripts, 1 sensor"]
    end
    subgraph ex["examples"]
        EX["example automations<br>automation.yaml (BP1)<br>frigate_smart_notifications/standalone.yaml,<br>with_object_filter.yaml (BP2)"]
    end
    BP1 -. "«use»" .-> P1
    BP2 -. "«use»" .-> P2
    BP2 -. "«use» MQTT confirmation (optional)" .-> BP1
    EX -. "«use»" .-> BP1
    EX -. "«use»" .-> BP2
```

The daily routine needs no package. A second Frigate instance takes a copy
of BP2's package with another prefix
(`examples/frigate_smart_notifications/second_instance_package.yaml`). The only link between the Frigate
blueprints is BP1's MQTT confirmation, a [contract](../bp1.en.md#mqtt-contract-prefixblueprintsobjectsevaluated):
each one works alone. `tests/` replays every blueprint in a disposable Home
Assistant ([testing](../testing.md)).

## Deployment

```mermaid
---
title: Where the blueprints run
---
flowchart LR
    subgraph frig["Frigate server"]
        FR["Frigate 0.18<br>API, port 5000 (internal)<br>generative AI"]
    end
    subgraph brk["MQTT broker (Frigate's)"]
        MQ["topics {prefix}/…"]
    end
    subgraph hah["Home Assistant host"]
        HA["Home Assistant<br>automations from the blueprints<br>packages: rest_command, scripts, sensor<br>Frigate, MQTT, mobile_app, to-do integrations"]
    end
    subgraph cloud["Push service"]
        PS["mobile_app push"]
    end
    subgraph ph["Phone"]
        APP["Companion app"]
    end
    FR -- "publish reviews, tracked_object_update" --> MQ
    MQ -- "subscribe" --> HA
    HA -- "publish evaluated (BP1)" --> MQ
    HA -- "HTTP rest_command" --> FR
    HA -- "notify" --> PS
    PS -- "push" --> APP
    APP -- "image, preview, Done button" --> HA
```

Frigate's port 5000 has no authentication: it stays reachable from Home
Assistant only. The phone loads the notification's image and preview from
Home Assistant (`/api/frigate/<client_id>/notifications/…`), never from
Frigate directly, and the Done button comes back as the
`mobile_app_notification_action` event.
