# Data model

What `sensor.frigate_smart_notifications` holds: BP2's only state, kept
across restarts. Model index: [README](README.md).

```mermaid
---
title: BP2 store, one entry per automation
---
classDiagram
    %% sync: store AutomationState
    %% sync: store Review
    %% sync: store PhoneNotification
    direction LR
    class Sensor["sensor.frigate_smart_notifications"]
    Sensor : +store map
    class AutomationState
    AutomationState : +key str {PK}
    AutomationState : +v int
    AutomationState : +evaluated map~str, float~
    class Review
    Review : +id str {PK}
    Review : +camera str
    Review : +severity str
    Review : +detections list~str~
    Review : +labels list~str~
    Review : +end float [0..1]
    Review : +seen float
    Review : +t0 float [0..1]
    Review : +sent map~str, float~
    Review : +why list~str~
    Review : +hidden bool
    Review : +late bool
    Review : +retries int
    Review : +timer float [0..1]
    class PhoneNotification
    PhoneNotification : +device str {PK}
    PhoneNotification : +active bool
    PhoneNotification : +level str
    PhoneNotification : +rang_priority bool
    PhoneNotification : +hash str
    PhoneNotification : +at float
    Sensor "1" *-- "*" AutomationState : store
    AutomationState "1" *-- "0..30" Review : reviews
    Review "1" *-- "*" PhoneNotification : phones
```

Each BP2 run reads its entry (`key` = `id_` + the automation's id) and
writes it back through the event `frigate_smart_notifications_store`; the
[package](../../examples/packages/frigate_smart_notifications.yaml)'s
template sensor stores it, outside the recorder. `{PK}` marks a map key, not
a stored field. The ids (`id`, `detections`, the keys of `evaluated`, BP1's
confirmed objects) are Frigate's; `device` is a `mobile_app` device.
`sent` maps `<rule index>:<rule name>|<camera or *>|<label or *>` to the
rule's first send, which the other reviews' cooldown reads. `timer` is the
wake-up the timer script was started for: a later one waits for it, and the
run it wakes up starts the later one. `hash` stops a
notification that has not changed from being sent again. The store keeps at
most 30 reviews, seen within an hour (or the longest cooldown plus ten
minutes, if longer); reviews never notified go first.

BP1 keeps nothing: it writes the object's `sub_label` in Frigate. The daily
routine keeps its state in the routine's to-do item (`needs_action` or
`completed`).
