# Dynamic model

Process view and scenarios (+1) of the blueprints: what each one does for
whom, then the runs whose order or decisions the guides only describe in
words. Model index: [README](README.md).

## Use cases

What the automations made from the blueprints do, and for whom. The boundary
is Home Assistant running these automations; Frigate starts the Frigate
blueprints' cases with its MQTT messages; the clock and the resident start
the routine's.

```mermaid
---
title: Use cases of the blueprints
---
flowchart LR
    FR["Frigate"]
    CL["Clock"]
    RS["Resident"]
    subgraph sys["Home Assistant automations made from the blueprints"]
        UC1(["UC1 Mark a false alarm (BP1)"])
        UC1a(["Write the AI sentence in the camera's activity"])
        UC2(["UC2 Notify a review (BP2)"])
        UC2a(["Withdraw a false alarm's notification"])
        UC2b(["Hide an alert outside the hours"])
        UC3(["UC3 Remind a routine"])
        UC4(["Reset a routine"])
        UC5(["Tick a routine"])
    end
    PH["Phone (Companion app)"]
    FR --- UC1
    FR --- UC2
    CL --- UC3
    CL --- UC4
    RS --- UC5
    UC2 --- PH
    UC3 --- PH
    UC1a -. "«extend» [camera_activity]" .-> UC1
    UC2a -. "«extend» [exclusion, every object marked]" .-> UC2
    UC2b -. "«extend» [hide_outside_hours, ended, only hours]" .-> UC2
```

BP2 does not include UC1: it only reads the confirmations that BP1
publishes, and works without them.

| UC1 | Mark a false alarm |
|---|---|
| Description | Set or remove the false alarm mark of a Frigate object from the AI's JSON verdict, then confirm it |
| Primary actor | Frigate |
| Preconditions | The `frigate_api` package is installed; Frigate's AI answers with the [expected JSON](../bp1.en.md#expected-json-answer); the automation's instance and cameras are valid |
| Postconditions | Frigate shows the sub label that the verdict asks for, read back; `{prefix}/blueprints/objects/evaluated` is published |
| Main scenario | 1. Frigate publishes the object's description on `{prefix}/tracked_object_update`. 2. BP1 checks the scope and reads the event (`rest_command.<api>_event`). 3. BP1 decides from the saved description: accept, reject or keep. 4. BP1 writes the mark or its removal (`rest_command.<api>_sub_label`). 5. BP1 reads the event again until it shows the value. 6. BP1 publishes the confirmation. |
| Alternate scenarios | 2a. Invalid configuration, object out of scope or read failed: nothing is written; end. 4a. Nothing to write (mark already right, keep): go to 6. 4b. Frigate refuses the write (HTTP 4xx): warning; end without confirmation. 5a. The value is not visible after ten reads, or the description changed: logged; end without confirmation. |
| Trigger | A `{prefix}/tracked_object_update` message of type `description` |

| UC2 | Notify a review |
|---|---|
| Description | One notification per Frigate review and phone, following the rules |
| Primary actor | Frigate |
| Preconditions | MQTT on Frigate's broker; the `frigate_smart_notifications` package is installed; a rule holds at least one phone |
| Postconditions | Each phone that a rule allows shows one notification tagged with the review; the review is kept in the store |
| Main scenario | 1. Frigate publishes a review on `{prefix}/reviews`. 2. The automation reads its state and the review's objects. 3. It gives every rule a status ([activity](#status-of-a-rule-bp2)). 4. A rule waits for the AI description: the timer is set for the deadline. 5. The description comes, or the deadline passes: steps 2 and 3 again. 6. A rule is allowed: the state is saved, then the send script notifies each of its phones. |
| Alternate scenarios | 1a. No rule concerns the review: nothing is kept; end. 3a. Every rule gives a filter status (hours, presence, delay): nothing is sent; the review's next message goes back to 2. 5a. The description comes after the send: quiet update (`silent_updates`); end. 5b. The priority rises: the phone rings again once (`renotify_on_priority`). 6a. A phone has no notify action: its send fails alone, in the log. |
| Trigger | A message on `{prefix}/reviews` |

| UC3 | Remind a routine |
|---|---|
| Description | Notify the phones while the routine's to-do item is not ticked |
| Primary actor | Clock |
| Preconditions | The to-do list exists; the phones have the Companion app |
| Postconditions | The phones show the reminder, tagged `routine_<slug>`, with the day's Done button |
| Main scenario | 1. The reminder time comes: the fixed time, or the wake-up time plus the delay. 2. The automation finds the routine's item in the list, or creates it. 3. It checks the day, the end time, the person, the extra conditions and that the item is not ticked. 4. It notifies each phone. |
| Alternate scenarios | 1a. Home Assistant starts after a reminder of today that it missed: catch-up once; go to 2. 3a. A check fails: nothing is sent for this reminder; end. 4a. A phone without a notify action stops the sends to the phones after it. |
| Trigger | The fixed time, the wake-up time plus the delay, or Home Assistant's start |

## A review notified (BP2)

Runs share nothing but the automation's entry in
`sensor.frigate_smart_notifications`. Each message reads it, decides, then
writes it back before sending, so a message queued behind it
(`mode: queued`) sees the review as this run left it. The timer script waits
outside the automation's queue, so it blocks no message.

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

When the description wins, the timer still fires at the deadline and that
run finds nothing new to send. A BP1 confirmation
(`{prefix}/blueprints/objects/evaluated`) takes the same path as a
description, but is written to the store at once, before the review is
looked up. The timer is also started to send a deferred update
(`min_update_interval`) or to read the API again (2 s later, three times at
most, when it did not answer). `frigate_api` is the default
`api_connection`.

## Status of a rule (BP2)

Each message gives every rule one status, in the form's order; the first
guard that holds sets it.

```mermaid
---
title: Status of one rule for one review
---
flowchart TD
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
    D8 -->|"[else]"| AL["status = allowed<br>(first time for this review:<br>the rule's cooldown starts)"]
    NP & NM & RJ & WT & HD & HR & PR & DL & AL --> M{" "}
    M --> E(((" ")))
    style I fill:#000,stroke:#000
```

An *admissible* object is, without the exclusion, every object the rule
wants; with it, one read as unmarked and confirmed by BP1, and after the
deadline with `allow_unmarked`, also one read as unmarked or not read. The
description is awaited with `wait_for_ai`, BP1's confirmation with the
exclusion. A *priority skip*: the rule's level is priority and its matching
`priority_ignores_*` is on. The cooldown runs while another kept review was
sent by the same rule (same camera unless `shared_cooldown`, each of its
object types if `cooldown_per_object`) less than `cooldown` minutes ago; a
rule that already sent this review skips it. A rule `waiting`, or `held`
before the deadline, starts the timer for the deadline. The review keeps the
statuses, in the rules' order, in its `why` list in the [store](data.md);
the guide's **Per phone** combines those of the rules that hold each phone.

## A false alarm confirmed (BP1)

How BP1 marks an object, then tells BP2. BP1 trusts the event it reads back
from Frigate, never the MQTT message.

```mermaid
---
title: An object rejected by the AI, marked then confirmed
---
sequenceDiagram
    participant F as Frigate
    participant B as BP1 automation (queued)
    participant L as Activity (logbook)
    participant N as BP2 automation (exclusion on)

    F-)B: {prefix}/tracked_object_update (type description)
    B->>F: rest_command.frigate_api_event (GET /api/events/{id})
    F-->>B: event: camera, label, sub_label, description
    opt camera_activity and a sentence in the description
        B->>L: logbook.log (camera entity, sentence)
    end
    Note over B: Decision: reject. The mark is missing
    B->>F: rest_command.frigate_api_sub_label (POST, the mark)
    F-->>B: HTTP status
    loop every 0.5 s, ten reads at most, until the mark shows
        B->>F: rest_command.frigate_api_event
        F-->>B: event
    end
    B-)N: {prefix}/blueprints/objects/evaluated (event_id, camera)
```

The decision and the write follow the tables of the
[BP1 guide](../bp1.en.md#how-it-works). A refused write (HTTP 4xx), a mark
still not visible or a description replaced ends the run without the
confirmation.

## Routine item (daily routine)

The routine's to-do item is the only object with a life cycle in the daily
routine: its status decides whether a reminder goes out.

```mermaid
---
title: Status of the routine's to-do item
---
stateDiagram-v2
    [*] --> needs_action : run, item missing / todo.add_item
    needs_action --> completed : Done button [today's action] / todo.update_item
    needs_action --> completed : ticked on a to-do card
    completed --> needs_action : midnight, or start after a missed midnight / todo.update_item
    needs_action --> needs_action : reminder [day, before end_time, person home, extra conditions] / notify the phones
```

A run creates the item when it is missing, also after it was deleted
by hand.
