# Frigate Smart Notifications (BP2)

[Français](frigate_smart_notifications.fr.md) · [Tests (French)](frigate_smart_notifications-tests.md)

Home Assistant blueprint that notifies Frigate reviews on phones (Companion
app) according to repeatable rules. It works with any Frigate camera, alone or
with the Frigate AI object filter blueprint (BP1). It validates no class,
writes no label in Frigate and never calls an AI provider.

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_smart_notifications.yaml)

## Requirements

- Home Assistant 2026.12 or later, MQTT set up on Frigate's broker, the Frigate
  integration (cameras registered in HA).
- The Companion app on every phone to notify.
- Two YAML packages, once (a blueprint can create no REST command, sensor
  or script):
  - [`examples/packages/frigate_api.yaml`](../examples/packages/frigate_api.yaml),
    the Frigate API access shared with the object filter blueprint (BP1),
    whose `frigate_api_review` BP2 uses;
  - [`examples/packages/frigate_smart_notifications.yaml`](../examples/packages/frigate_smart_notifications.yaml):
    two more reads (`frigate_api_review_id`, `frigate_api_events`), the
    notifications' state kept across restarts
    (`sensor.frigate_smart_notifications`) and a timer that wakes the
    automation up without holding its queue
    (`script.frigate_smart_notifications_timer`), the send script
    (`script.frigate_smart_notifications_send`) and the history exclusion.

  Copy them to `<config>/packages/`, enable packages in `configuration.yaml`,
  replace `http://frigate.example:5000` with Frigate's internal address (port
  5000, never exposed to the Internet), then restart:

  ```yaml
  homeassistant:
    packages: !include_dir_named packages
  ```

  The reads send `X-Cache-Bypass: 1`: without it, Frigate 0.18.4's nginx
  serves JSON answers up to 5 s old (stale mark or description).

The package also keeps the state sensor and its events out of the history
(`recorder: exclude:`, merged with your configuration): the state is larger
than the history accepts, and the sensor keeps it itself.

## Configuration

One automation targets one Frigate instance. It holds as many rules as
needed; every enabled rule is evaluated.

### General settings (fields 1 to 7)

| No. | Field (YAML key) | Default |
|---|---|---|
| 1 | Frigate instance (`frigate_instance`) | required |
| 2 | Exclude false positives (`exclude_false_positives`) | off |
| 3 | Quiet notification updates (`silent_updates`) | on |
| 4 | Longest wait before notifying (`max_wait`, advanced) | 8 s |
| 5 | When the object filter blueprint does not answer (`no_confirmation`, advanced) | allow unmarked objects |
| 6 | Shortest time between updates (`min_update_interval`, advanced) | 2 s |
| 7 | MQTT prefix (`mqtt_prefix`, advanced) | `frigate` |

Settings outside the 37 fields, required by HA's limits: `bp1_automation`
(optional BP1 automation: while it is not `on`, the exclusion pauses),
`api_connection` (prefix of the instance's REST commands, `frigate_api`, as in
BP1), `false_positive_label` (BP1's mark, `false_positive`) and `review_url`
(the camera's reviews page, for the Video button).

### Rules (fields 8 to 37)

| No. | Key | Default |
|---|---|---|
| 8 | `name` | required |
| 9 | `enabled` | on |
| 10 | `cameras` | empty = every camera of the instance |
| 11 | `severities` | `[alert]` |
| 12 | `objects` | empty = all |
| 13 | `priority_fields` | `[delivery]` |
| 14 | `presence` | `always`; `any_present`, `none_present`, `all_present`, `any_absent` |
| 15 | `presence_zone` | `zone.home` |
| 16 | `people` | empty = every `person` entity |
| 17 | `days` | all seven |
| 18-19 | `start_time`, `end_time` | 00:00 and 00:00 (all day) |
| 20 | `cooldown` | 10 min |
| 21 | `shared_cooldown` | on |
| 22 | `cooldown_per_object` | off |
| 23 | `wait_for_ai` | on |
| 24-26 | `priority_ignores_hours`, `_presence`, `_cooldown` | on |
| 27 | `renotify_on_priority` | on |
| 28 | `devices` | required |
| 29 | `critical` | `never`; `priority`, `always` |
| 30-31 | `show_image`, `show_description` | on |
| 32 | `tap_action` | `review`; `live`, `none` |
| 33-34 | `video_button`, `live_button` | on |
| 35-37 | `title`, `message`, `sound` | automatic |

Title and message accept `{camera}`, `{objects}`, `{description}` and
`{level}`: a value of a repeatable rule is not a Jinja template.

Examples: [`examples/frigate_smart_notifications/`](../examples/frigate_smart_notifications/).

## Behaviour

**Messages read**: `{prefix}/reviews` (reviews), `{prefix}/tracked_object_update`
(AI descriptions) and, with the exclusion, `{prefix}/blueprints/objects/evaluated`
(BP1's confirmations). They may come in any order. Each message reads the
review's objects from the API (`/api/event_ids`), once for every rule. The
review itself is read (`/api/review/...`) only while the automation does not
know it yet. A review no rule concerns is not kept; an unknown review over
for more than a minute is never notified. Beyond 30 kept reviews, the ones
never notified go first.

**Wait**: the first time a rule concerns a review, one deadline (8 s) is set.
The rule waits for its objects' description (`wait_for_ai`) and BP1's
confirmation (with the exclusion); it notifies as soon as both are there, at
the latest at the deadline. An update never moves the deadline. Without a
description the alert stays classic, with no invented priority.

**Objects**: with the exclusion, a marked object is skipped; without a
confirmation at the deadline, field 5 applies. An incomplete API answer is
never a rejection. In standalone mode marks are ignored.

**Priority**: a field of `priority_fields` equal to the JSON boolean `true` in
the description of an eligible object. A string `"true"`, a number or a
missing field gives no priority. A marked object prioritizes nothing.

**Text shown**: the JSON's `description` sentence, or a plain sentence. Never
raw JSON: invalid or fenced JSON keeps the classic alert text (the objects).

**Filters**: hours, presence, delay between notifications; a priority skips
them according to fields 24 to 26. The critical sound bypasses no filter.

**Per phone**: the highest level among the allowed rules; the content of the
first allowed rule at that level, in the form's order; the critical sound if
an allowed rule asks for it. One notification per instance, review and phone
(same `tag`). Each send runs in its own script
(`script.frigate_smart_notifications_send`), after the state is saved: a phone
without a notify action (no push, disabled) fails alone, in the log, without
making the others ring again.

| Transition | Result |
|---|---|
| Nothing sent → rule allowed | First send, even late |
| Normal → priority | One new ring per review (field 27) |
| Priority → normal | Never a sound; quiet update if enabled |
| Content changed | Quiet update (fields 3 and 6); duplicates ignored |
| Every relevant object marked | Withdrawn (exclusion on, no other rule keeps it) |
| Mark removed afterwards | Examined again, sent again |

**Touch and buttons**: touching opens the exact review's preview, served by
HA's Frigate integration. The Video button exists only when `review_url` is
set. With Advanced Camera Card, unchanged:

```text
/lovelace/<dashboard>?advanced-camera-card-action.camera_select={camera}&advanced-camera-card-action.review
```

This page opens the **camera's latest review**, not always the notified one
when more activity followed. The card's cameras need `id: <Frigate name>`
(`{camera}` is the camera's name in Frigate). It is a relative path: it opens
in the app, with its session. Otherwise there is no Video button: HA serves a review's video
(`/api/frigate/<client_id>/vod/...`) only to a logged-in user, and an object's
clip is never offered instead. The Live button opens the camera
(`entity_id:camera.x`). The `tag` is short and stable
(`frigate-<last 8 characters of the instance>-<review>`, 64 bytes at most,
iOS's limit; beyond that, `frigate-` followed by an md5 digest). Sends go
through a single queue (`script.frigate_smart_notifications_send`,
`mode: queued`): they leave in order, but a slow push relay delays the next
ones, by up to 10 s per send (`mobile_app`'s timeout).

## Defaults

| Question | Default | Other options |
|---|---|---|
| Start of the delay between notifications | The rule's first effective send for a review; neither updates nor later detections extend it; a withdrawn review (all marked) does not count | Last detection (the Netvue integration's behaviour) |
| Two rules at the same level | Content of the first rule of the form's list; critical sound if an allowed rule asks for it | Merge the contents |
| Second priority rise | One priority ring per review and phone; then quiet updates. Field 27 off: no second ring | Ring at each rise |
| Days and midnight | The day checked is the day the hours start (22:00-07:00 on Friday covers Saturday 03:00) | Current calendar day |
| Unknown presence | A person unavailable is not in the zone: with "all present", they block the send | Count them present |
| API down with the exclusion | With no answer or confirmation at the deadline, field 5 decides: `allow_unmarked` (default) sends the alert of an object whose mark is unknown | `suspend`: nothing is sent without a confirmation or an answer (strict) |
| Review not there yet (404) | Wait for the review's message, which makes it known | Read the API again apart |

## Limits

- The MQTT prefix, the API and BP1's mark cannot be derived from the
  instance: an MQTT trigger only takes a limited template and a blueprint
  reads neither Frigate's configuration nor another blueprint's. HA cannot
  detect BP1's scope or mark: the exclusion is chosen by hand; only the
  `on`/`off` state of the chosen BP1 automation is read.
- HA's repeatable form adds, edits, reorders and deletes a rule, but does
  not duplicate it (copy in YAML). A new rule gets every default; a rule
  written in YAML without a key shows it empty while the blueprint applies
  the default. HA accepts a rule without a phone (`devices: []`): it sends
  nothing (status `no phone`).
- A camera whose entity is unavailable is not notified (the selection is
  never widened).
- Two automations targeting the same phone and review share the
  notification (same `tag`) but each rings.
- No resumption after a HA restart (v1): a wait or a deferred update in
  progress is dropped. The kept state only prevents ringing twice; the
  review's next message (update, end) handles it again.
- Real Android and iOS not tested: replacement, withdrawal, critical sound,
  opening the preview, the `review_url` page and `entity_id:` remain to check on devices.
- Android, to check: after the notification is swiped away, a quiet update
  (`alert_once`) creates a new notification that may ring. Untested
  hypothesis; turning field 3 off avoids it.
