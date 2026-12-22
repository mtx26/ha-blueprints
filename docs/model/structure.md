# Structural model

Logical view. A blueprint is YAML, not code with classes: this view shows
each blueprint as a class whose attributes are its inputs (the YAML keys),
and the package parts it calls as stereotyped classes. The guides give every
input; the classes below keep the ones that shape the behaviour. Model
index: [README](README.md).

```mermaid
---
title: Blueprints, their inputs and what they call
---
classDiagram
    direction LR
    class BP1["frigate_false_positive_filter"]
    <<blueprint>> BP1
    BP1 : +frigate_instance config_entry
    BP1 : +cameras entity[*]
    BP1 : +priority_accept_fields str[*]
    BP1 : +priority_reject_fields str[*]
    BP1 : +false_positive_label str
    BP1 : +camera_activity bool
    BP1 : +mqtt_prefix str
    BP1 : +api_connection str
    class BP2["frigate_smart_notifications"]
    <<blueprint>> BP2
    BP2 : +frigate_instance config_entry
    BP2 : +hide_outside_hours bool
    BP2 : +exclude_false_positives bool
    BP2 : +bp1_automation entity
    BP2 : +no_confirmation str
    BP2 : +max_wait float
    BP2 : +min_update_interval float
    BP2 : +mqtt_prefix str
    BP2 : +api_connection str
    class Rule
    <<rule>> Rule
    Rule : +name str
    Rule : +enabled bool
    Rule : +devices device[1..*]
    Rule : +cameras entity[*]
    Rule : +severities str[*]
    Rule : +objects str[*]
    Rule : +days, start_time, end_time
    Rule : +presence, presence_zone, people
    Rule : +cooldown float
    Rule : +wait_for_ai bool
    Rule : +priority_fields str[*]
    Rule : +critical str
    class API1["frigate_api.yaml"]
    <<rest_command>> API1
    API1 : +frigate_api_event(event_id)
    API1 : +frigate_api_sub_label(event_id, sub_label)
    class API2["frigate_smart_notifications.yaml"]
    <<rest_command>> API2
    API2 : +frigate_api_review_id(review_id)
    API2 : +frigate_api_events(ids)
    API2 : +frigate_api_reviewed(review_id)
    class Timer["frigate_smart_notifications_timer"]
    <<script>> Timer
    Timer : +turn_on(automation, review_id, seconds)
    class Send["frigate_smart_notifications_send"]
    <<script>> Send
    Send : +turn_on(service, data)
    class Store["sensor.frigate_smart_notifications"]
    <<sensor>> Store
    Store : +store map
    class DR["daily_routine"]
    <<blueprint>> DR
    DR : +routine_name str
    DR : +todo_list entity
    DR : +reminder_mode str
    DR : +reminder_time, wake_sensor, wake_delay
    DR : +end_time time
    DR : +weekdays str[*]
    DR : +person entity
    DR : +extra_conditions condition[*]
    DR : +phones device[1..*]
    class Notify["notify.mobile_app_#lt;phone#gt;"]
    <<interface>> Notify
    BP2 "1" *-- "*" Rule : rules
    BP1 ..> API1 : «call»
    BP2 ..> API2 : «call»
    BP2 ..> Timer : «call»
    BP2 ..> Send : «call»
    BP2 ..> Store : «send» store event
    Timer ..> BP2 : «send» timer event
    BP2 ..> BP1 : «subscribe» evaluated
    Send ..> Notify : «call»
    DR ..> Notify : «call»
```

`rest_command` names start with `api_connection` (`frigate_api` by
default); a second Frigate gets a copy with another prefix. The package
[`frigate_smart_notifications.yaml`](../../examples/packages/frigate_smart_notifications.yaml)
holds `API2`, the two scripts and the sensor; BP1's
[`frigate_api.yaml`](../../examples/packages/frigate_api.yaml) holds `API1`.
A rule lives only in its automation's `rules` list, hence the composition.
BP2 subscribes to BP1's MQTT confirmation only with
`exclude_false_positives`; the daily routine calls no package, only Home
Assistant's `todo` actions and the phones' notify actions.
