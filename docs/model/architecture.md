# Architectural model

Where the blueprints run and what they talk to. Model index:
[README](README.md).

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

Each blueprint is imported into Home Assistant; BP1 and BP2 each need a
package in `config/packages/` for what a blueprint cannot create
(`rest_command`, scripts, the store sensor). The blueprints depend on each
other only through BP1's MQTT
[confirmation](../bp1.en.md#mqtt-contract-prefixblueprintsobjectsevaluated).
Frigate's port 5000 has no authentication: only Home Assistant reaches it.
