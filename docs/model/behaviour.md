# Dynamic model

The two BP2 runs that the guide can only describe in words. Model index:
[README](README.md).

## A review notified (BP2)

What happens between Frigate's messages and the phone, and why a queued
message always sees the state the previous one left.

```mermaid
---
title: A new alert, notified once its AI description is there
---
sequenceDiagram
    participant F as Frigate
    participant A as BP2 automation (queued)
    participant S as sensor.frigate_smart_notifications
    participant T as script.frigate_smart_notifications_timer
    participant N as script.frigate_smart_notifications_send
    participant P as Phone (Companion app)

    F-)A: {prefix}/reviews (new review, alert)
    A->>S: read the automation's entry
    S-->>A: kept reviews, BP1 confirmations
    A->>F: rest_command.frigate_api_events (GET /api/event_ids)
    F-->>A: the review's objects, no description yet
    Note over A: Each matching rule: waiting. Deadline = now + max_wait
    A-)S: event frigate_smart_notifications_store (review kept)
    Note over A,S: Waits until the sensor shows this version (5 s at most)
    A-)T: script.turn_on (automation, review_id, seconds to the deadline)
    alt description before the deadline
        F-)A: {prefix}/tracked_object_update (description of an object)
        Note over A: Matched to the kept review that lists this object
    else deadline first
        T-)A: event frigate_smart_notifications_timer (automation, review_id)
    end
    A->>S: read the automation's entry
    S-->>A: the review kept above
    A->>F: rest_command.frigate_api_events (GET /api/event_ids)
    F-->>A: the objects, with their description if Frigate has one
    Note over A: A rule is allowed: one send for each of its phones
    A-)S: event frigate_smart_notifications_store (phone notified)
    A-)N: script.turn_on (notify action, data with the review's tag)
    N->>P: notify.mobile_app_#lt;phone#gt; (title, message, data)
```

Each run reads the automation's entry in the store, decides, and writes it
back before sending. If the sensor does not show the new version within
5 s, the run warns in the log and sends anyway. The timer script waits outside the automation's queue.
When the description wins, the timer still fires at the deadline and finds
nothing new to send. A BP1 confirmation follows the description's path.

## Status of a rule (BP2)

Why a rule did not notify: each message gives every rule the status of the
first guard that holds, kept in the review's `why` list ([store](data.md)).

```mermaid
---
title: Status of one rule for one review
---
flowchart TD
    %% sync: statuses blueprints/automation/frigate_smart_notifications.yaml
    I((" ")) --> D1{" "}
    D1 -->|"[enabled, no registered phone]"| NP["status = no phone"]
    D1 -->|"[else]"| D2{" "}
    D2 -->|"[disabled, other camera or severity,<br>or no object the rule wants]"| NM["status = no match"]
    D2 -->|"[else]"| T0["Start the review's deadline<br>(once per review: now + max_wait)"]
    T0 --> D3{" "}
    D3 -->|"[exclusion, every wanted object<br>read and marked]"| RJ["status = rejected"]
    D3 -->|"[else]"| D4{" "}
    D4 -->|"[before the deadline, an object lacks an<br>awaited description or confirmation]"| WT["status = waiting"]
    D4 -->|"[else]"| D5{" "}
    D5 -->|"[no admissible object]"| HD["status = held"]
    D5 -->|"[else]"| D6{" "}
    D6 -->|"[outside the days and hours,<br>no priority skip]"| HR["status = hours"]
    D6 -->|"[else]"| D7{" "}
    D7 -->|"[presence condition false,<br>no priority skip]"| PR["status = presence"]
    D7 -->|"[else]"| D8{" "}
    D8 -->|"[cooldown running,<br>no priority skip]"| DL["status = delay"]
    D8 -->|"[else]"| D9{" "}
    D9 -->|"[read again after a start,<br>over for more than a minute]"| LT["status = late"]
    D9 -->|"[else]"| AL["status = allowed<br>(first time for this review:<br>the rule's cooldown starts)"]
    NP & NM & RJ & WT & HD & HR & PR & DL & LT & AL --> M{" "}
    M --> E(((" ")))
    style I fill:#000,stroke:#000
```

*Admissible*: with the exclusion, read as unmarked and confirmed by BP1, or
after the deadline with `allow_unmarked`, unmarked or not read; without it,
every wanted object. *Priority skip*: the rule's level is priority and its
`priority_ignores_*` for that check is on. A rule `waiting`, or `held`
before the deadline, sets the timer for the deadline. A rule `no phone`
writes a warning in Home Assistant's log at the review's first message. For a
review that is `late`, the days and hours are those of its end, not of the
moment it is read again.
