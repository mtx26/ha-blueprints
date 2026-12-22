# Software model

A simplified model of the three Home Assistant automation blueprints of this
repository (BP1, the Frigate AI false alarm filter; BP2, the Frigate smart
notifications; the daily routine), for whoever maintains or extends them.
The guides say how to use each blueprint; this model shows how they are
built and how they run.

| Model | 4+1 view | Diagrams |
|---|---|---|
| Architectural | Development, physical | [Components](architecture.md#components), [deployment](architecture.md#deployment) |
| Structural | Logical | [Blueprints, their inputs and what they call](structure.md) |
| Dynamic | Process, scenarios (+1) | [Use cases and their specifications](behaviour.md#use-cases), [a review notified (BP2)](behaviour.md#a-review-notified-bp2), [status of a rule (BP2)](behaviour.md#status-of-a-rule-bp2), [a false alarm confirmed (BP1)](behaviour.md#a-false-alarm-confirmed-bp1), [routine item](behaviour.md#routine-item-daily-routine) |
| Data | Persistent data | [BP2 store and Frigate data](data.md#bp2-store-and-the-frigate-data-it-points-to), [daily routine](data.md#daily-routine) |

Views of Philippe Kruchten's 4+1 model used here:

- Architectural model: development view (modules and their dependencies)
  and physical view (where they run).
- Structural model: logical view. A blueprint has no classes: each one is
  drawn as a class whose attributes are its inputs.
- Dynamic model: process view (sequences, states, activities) and scenarios
  (use cases and their specifications).
- Data model: what is kept between runs, where, and who writes it.

The diagrams use the names of the code: input keys, entities, scripts,
events, MQTT topics and `rest_command` names.
