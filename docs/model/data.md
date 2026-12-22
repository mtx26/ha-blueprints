# Data model

What the blueprints keep between runs, where, and who writes and reads it.
Model index: [README](README.md). The blueprints have no database of their
own: BP2 keeps its state in a template sensor, BP1 writes into Frigate, the
daily routine into a to-do list.

## BP2 store and the Frigate data it points to

```mermaid
---
title: BP2 notification state, and the Frigate records it refers to
---
classDiagram
    direction LR
    class Sensor["sensor.frigate_smart_notifications"]
    <<sensor>> Sensor
    Sensor : +state int
    class AutomationState
    AutomationState : +key str {PK}
    AutomationState : +v int
    class Review
    Review : +id str {PK} {FK}
    Review : +camera str
    Review : +severity str
    Review : +detections list~str~ {FK}
    Review : +labels list~str~
    Review : +start float
    Review : +end float [0..1]
    Review : +seen float
    Review : +t0 float [0..1]
    Review : +sent map~str, float~
    Review : +why list~str~
    Review : +hidden bool
    Review : +retries int
    Review : +timer float [0..1]
    class PhoneNotification
    PhoneNotification : +device_id str {PK} {FK}
    PhoneNotification : +active bool
    PhoneNotification : +level str
    PhoneNotification : +rang_priority bool
    PhoneNotification : +hash str
    PhoneNotification : +at float
    class Confirmation
    Confirmation : +event_id str {PK} {FK}
    Confirmation : +at float
    class FrigateReview
    <<Frigate>> FrigateReview
    FrigateReview : +id str {PK}
    FrigateReview : +camera str
    FrigateReview : +severity str
    FrigateReview : +data.detections list~str~ {FK}
    class FrigateEvent
    <<Frigate>> FrigateEvent
    FrigateEvent : +id str {PK}
    FrigateEvent : +camera str
    FrigateEvent : +label str
    FrigateEvent : +sub_label str [0..1]
    FrigateEvent : +data.description str [0..1]
    Sensor "1" *-- "*" AutomationState : store
    AutomationState "1" *-- "0..30" Review : reviews
    AutomationState "1" *-- "*" Confirmation : evaluated
    Review "1" *-- "*" PhoneNotification : phones
    Review "*" --> "1" FrigateReview : id
    Review "*" --> "*" FrigateEvent : detections
    Confirmation "*" --> "1" FrigateEvent : event_id
    FrigateReview "*" --> "1..*" FrigateEvent : data.detections
```

| Data | Stored in | Written by | Read by |
|---|---|---|---|
| `AutomationState` and its parts | The `store` attribute of `sensor.frigate_smart_notifications`, a trigger-based template sensor of the [package](../../examples/packages/frigate_smart_notifications.yaml) that restores it at start; kept out of the recorder | Each BP2 automation, through the event `frigate_smart_notifications_store` (`key`, `value`): the sensor replaces that automation's entry | The same automation, at the start of each run |
| `FrigateReview`, `FrigateEvent` | Frigate's database | Frigate; BP1 writes `sub_label` (the mark, or `""` to remove it) | BP1 (`GET /api/events/{id}`), BP2 (`/api/event_ids`, `/api/review/{id}`) |

Constraints kept by the code:

- `AutomationState.key` is `id_` followed by the automation's id (its
  entity id when it has none); one entry per automation, so two automations
  never share a state.
- `v` grows with each write. A run waits until the sensor shows its own `v`,
  so the next queued run reads this one's state.
- `Review.id` and `Confirmation.event_id` are Frigate ids, checked against
  `^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$` before they are kept.
- `Review.sent` maps `<rule index>:<rule name>|<camera or *>|<label or *>` to
  the time of the rule's first send for this review: the cooldown of the
  other reviews reads it.
- `PhoneNotification.device_id` is a `mobile_app` device of a rule; `hash`
  is the md5 of the title, message, image and touch target, so an unchanged
  notification is not sent again.
- Reviews and confirmations seen within the last hour (or the longest
  cooldown plus ten minutes, when longer) are kept, at most 30 reviews; over
  30, the reviews never notified go first.

BP1 keeps no state of its own. Besides the sub label, it writes one
activity (logbook) entry per AI sentence on the camera entity, kept by Home
Assistant's recorder.

## Daily routine

```mermaid
---
title: The routine's to-do item
---
classDiagram
    direction LR
    class TodoList["todo list entity"]
    <<entity>> TodoList
    TodoList : +entity_id str {PK}
    class TodoItem
    TodoItem : +uid str {PK}
    TodoItem : +summary str
    TodoItem : +status needs_action or completed
    TodoList "1" *-- "*" TodoItem : items
```

One item per routine: its `summary` equals the routine's name, case and
surrounding spaces ignored. The to-do integration (for example Local
To-do) stores it; the automation creates it, ticks it from the Done button
and resets it at midnight; the resident may tick it on any card. The
automation also reads its own `last_triggered`, kept by Home Assistant, to
catch up after a restart.
