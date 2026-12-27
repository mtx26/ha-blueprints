# Frigate – Smart notifications (BP2)

Blueprint: [`blueprints/automation/frigate_smart_notifications.yaml`](../blueprints/automation/frigate_smart_notifications.yaml) · [Tests](testing.md)

Home Assistant blueprint that notifies Frigate reviews on phones (Companion
app) according to repeatable rules. It works with any Frigate camera, alone or
with the [Frigate – AI false alarm filter blueprint (BP1)](bp1.en.md). It validates
no class, writes no label in Frigate and never calls an AI provider.
Tracking issue: [#25](https://github.com/mtx26/netvue-bridge/issues/25).

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_smart_notifications.yaml)

## Requirements

- Home Assistant 2026.12 or later, MQTT set up on Frigate's broker, the Frigate
  integration (cameras registered in HA).
- The Companion app on every phone to notify.
- The Frigate integration's notification proxy turned on (option "Enable the
  unauthenticated notification event proxy", on by default): the
  notification's image and review preview go through it.
- For descriptions and priorities: Frigate's generative AI, set to answer
  with the [expected JSON answer](bp1.en.md#expected-json-answer). Without
  AI, see **Wait** below.
- One YAML package, once (a blueprint can create no REST command, sensor
  or script):
  [`examples/packages/frigate_smart_notifications.yaml`](../examples/packages/frigate_smart_notifications.yaml):
  three reads of Frigate's API (`frigate_api_review_id`, for a review the
  automation no longer keeps when its timer ends, `frigate_api_events`, and
  `frigate_api_reviews`, once after each Home Assistant start),
  one write used only by `hide_outside_hours` (`frigate_api_reviewed`),
  the notifications' state kept across restarts
  (`sensor.frigate_smart_notifications`) and a timer that wakes the
  automation up without holding its queue
  (`script.frigate_smart_notifications_timer`), the send script
  (`script.frigate_smart_notifications_send`) and the history exclusion.
  BP1's package (`frigate_api.yaml`) is not needed. Without one of the
  scripts or the sensor, every run stops with an error in the log. If the
  sensor does not record the state within 5 s, the run still sends, with a
  warning in the log: an alert is never dropped, but a later message may
  ring again.

  Copy it to `<config>/packages/`, enable packages in `configuration.yaml`,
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

Second Frigate instance: add [`examples/frigate_smart_notifications/second_instance_package.yaml`](../examples/frigate_smart_notifications/second_instance_package.yaml),
then create one automation per instance (the instance's connection prefix and
MQTT prefix).

## Configuration

One automation targets one Frigate instance. It holds as many rules as
needed; every enabled rule is evaluated.

The tables give the form's labels, in order and without their bracketed
hints, and each field's YAML key; this guide names fields by their key.

Only the "Frigate" and "Notification rules" sections are open: picking the
instance and adding a rule (name, phones) is enough. The two other sections
are collapsed; their defaults suit a Frigate instance left as installed,
without BP1. Sections do not change the keys: an existing automation stays
valid unchanged. Why the MQTT prefix and the `rest_command` name are still
needed: [Why not a single Frigate field?](bp1.en.md#why-not-a-single-frigate-field)

### Sections

| Section | Form label | Key | Default |
|---|---|---|---|
| Frigate | Frigate instance | `frigate_instance` | required |
| Notification rules | Rules | `rules` | see below |
| Notification rules | Hide the alerts outside the hours | `hide_outside_hours` | off; see **Hiding the alerts outside the hours** |
| False alarm filter (optional), collapsed | Skip false alarms | `exclude_false_positives` | off |
| False alarm filter | False alarm filter automation (optional) | `bp1_automation` | empty; when set, the exclusion pauses while it is not `on` |
| False alarm filter | If the filter does not answer in time | `no_confirmation` | `allow_unmarked` (notify the objects not marked); `suspend` |
| False alarm filter | Sub label of a false alarm | `false_positive_label` | `false_positive`, BP1's mark |
| Advanced, collapsed | Reviews page | `review_url` | empty: touching opens the review's preview |
| Advanced | Update notifications quietly | `silent_updates` | on |
| Advanced | Longest wait before notifying (seconds) | `max_wait` | 8 s |
| Advanced | Shortest time between two updates (seconds) | `min_update_interval` | 2 s |
| Advanced | Object names | `object_names` | empty: Frigate's labels (`person`); a mapping such as `person: Personne` names them in the text |
| Advanced | Group the notifications | `notification_group` | `camera` (one group per camera); `rule`, `single` |
| Advanced | Android channel of a critical notification | `android_channel` | `alarm_stream` |
| Advanced | MQTT topic prefix | `mqtt_prefix` | `frigate` |
| Advanced | REST commands name | `api_connection` | `frigate_api`, as in BP1 |

### Rules (Notification rules section)

| Form label | Key | Default |
|---|---|---|
| Name | `name` | required |
| Enabled | `enabled` | on |
| Phones (Companion app) | `devices` | required |
| Cameras | `cameras` | empty = every camera of the instance |
| Notify for | `severities` | `[alert]` (Alerts); `detection` (Detections) |
| Objects | `objects` | empty = all |
| Days | `days` | all seven |
| From, Until | `start_time`, `end_time` | 00:00 and 00:00 (all day) |
| Only when | `presence` | `always`; `any_present`, `none_present`, `all_present`, `any_absent` |
| Zone | `presence_zone` | `zone.home` |
| People | `people` | empty = every `person` entity |
| Cooldown between notifications (minutes) | `cooldown` | 10 min |
| One cooldown for all the rule's cameras | `shared_cooldown` | on |
| Separate cooldown per object type | `cooldown_per_object` | off |
| Wait for the AI description | `wait_for_ai` | on; turn off without AI |
| Priority when the AI answers true for | `priority_fields` | `[delivery]` |
| Priority skips the days and hours, the presence check, the cooldown | `priority_ignores_hours`, `_presence`, `_cooldown` | on |
| Ring again once when the priority rises | `renotify_on_priority` | on |
| Critical notification | `critical` | `never`; `priority`, `always` |
| Volume of a critical notification (iOS) | `critical_volume` | 1.0 (0 to 1) |
| Show an image, Show the AI description | `show_image`, `show_description` | on |
| Show the names recognised by Frigate | `show_names` | on; see **Names** |
| Touching the notification opens | `tap_action` | `review`; `live`, `none` |
| Video button, Live button | `video_button`, `live_button` | on |
| Video button label, Live button label | `video_button_label`, `live_button_label` | `Video`, `Live` |
| Title, Message, Sound | `title`, `message`, `sound` | automatic |
| `{level}` of a priority notification, of a normal notification | `priority_label`, `normal_label` | `priority`, `normal` |

Title and message accept `{camera}`, `{names}` (see **Names**), `{objects}`
(the objects, named by `object_names`), `{description}` and `{level}` (`priority_label` or
`normal_label`): a value of a repeatable rule is not a Jinja template.

Examples: [`examples/frigate_smart_notifications/`](../examples/frigate_smart_notifications/).

## Behaviour

**Messages read**: `{prefix}/reviews` (reviews), `{prefix}/tracked_object_update`
(AI descriptions) and, with the exclusion, `{prefix}/blueprints/objects/evaluated`
(BP1's confirmations). They may come in any order. Each message reads the
review's objects from the API (`/api/event_ids`, at most 50 objects per
review), once for every rule. Only the review messages tell which review
holds an object: Frigate saves that link when it publishes them, so its API
knows it no sooner. A description or a confirmation whose object no kept
review lists yet waits for the review's message that lists it (the
confirmation is kept, the description is read then). A review no rule
concerns is not kept; an unknown review over for more than a minute is never
notified. Beyond 30 kept reviews, the ones never notified go first.

**One review, from Frigate to the phone**: the messages, the store and the
two scripts in order: [sequence diagram](model/behaviour.md#a-review-notified-bp2).

**Wait**: the first time a rule concerns a review, one deadline (8 s) is set.
The rule waits for its objects' description (`wait_for_ai`) and BP1's
confirmation (with the exclusion); it notifies as soon as both are there, at
the latest at the deadline. An update never moves the deadline. Without a
description the alert stays classic, with no invented priority. Without
generative AI in Frigate, turn `wait_for_ai` off in every rule; otherwise
each notification waits `max_wait` (8 s).

An alert that shows only its objects ("person") instead of the AI's sentence
means Frigate has no description for the object: check its event in Frigate's
**Explore**. With `tracked_object_end: false` in Frigate's
`objects.genai.send_triggers`, Frigate describes an object only after its
`after_significant_updates` (10 frames in motion in the
[example configuration](frigate-ai.md#example-prompt)),
so a short pass is never described. Set `tracked_object_end: true` and keep
`wait_for_ai` on. A description that comes after the deadline updates the
notification, as the transitions below describe.

**Names**: the sub label Frigate gives an object (a recognised face, a known
license plate) is added to the automatic title: "Garage · Alice". It only
informs: no name ever holds, delays or silences a notification, so a wrong one
hides nobody. A name found after the notification updates it quietly
(`silent_updates`). BP1's mark is never shown as a name. A custom title shows
the names only where it has `{names}`, empty when Frigate knows nobody.

**Objects**: with the exclusion, a marked object is skipped; without a
confirmation at the deadline, `no_confirmation` applies. An incomplete API answer is
never a rejection. In standalone mode marks are ignored.

**Priority**: a field of `priority_fields` equal to the JSON boolean `true` in
the description of an eligible object. A string `"true"`, a number or a
missing field gives no priority. With the exclusion, a marked object
prioritizes nothing.

**Text shown**: the JSON's `description` sentence, or a plain sentence. Never
raw JSON: invalid or fenced JSON keeps the classic alert text (the objects).

**Filters**: hours, presence, cooldown between notifications; a priority skips
them according to `priority_ignores_hours`, `_presence` and `_cooldown`. The critical sound bypasses no filter.

**Order of the checks**: each message gives every rule one status, set
by the first check that holds: [activity diagram](model/behaviour.md#status-of-a-rule-bp2).

**After a restart**: when Home Assistant has started, the automation reads
from Frigate the unreviewed reviews that are going on or ended within the last
hour (30 at most) and handles each as at its next message. A wait the
restart interrupted is resumed, and a review whose messages were missed is
notified or hidden. For a review that ended more than a minute before, nothing
new is sent (status `late`): it can only be withdrawn or hidden, and its days
and hours are those of its end, so one that ended outside the hours is still
hidden. The automation waits up to two minutes for Frigate's cameras to be
available again; a read that Frigate refuses writes a warning in the log and
is not retried. Without the `frigate_api_reviews` command (a package older
than the blueprint), that run alone stops with an error at each start.

**Hiding the alerts outside the hours** (`hide_outside_hours`, off): once a
review has ended and is settled (no wait left), if every rule it matches gave
`hours` and no phone was notified, the automation marks it reviewed in Frigate
(`POST /api/reviews/viewed`), once. The hours are judged when it ends: one
notified before its rule's end time stays. An alert that ended while Home
Assistant was stopped is hidden after the start (see **After a restart**),
unless the false alarm filter's verdict was missed too and `no_confirmation`
holds the notification: it then stays `held`. It then leaves the unreviewed lists that read
Frigate through Home Assistant, such as Advanced Camera Card's (`reviewed:
unreviewed`, its default). A priority that skips the hours, a rule that
notifies or another filter (presence, cooldown, false alarm) keeps it. The
review and its recording stay in Frigate. Frigate keeps the reviewed status
per user: the write goes through the package's connection, the internal port
(user `anonymous`), the one the Frigate integration uses; Frigate's own pages,
opened with a login, still list the review as unreviewed. A failed write is
logged as a warning and not retried.

**Per phone**: the highest level among the allowed rules; the content of the
first allowed rule at that level, in the form's order (texts, buttons, sound,
critical volume); the critical sound if an allowed rule asks for it. A
critical notification uses the `android_channel` channel on Android
(`alarm_stream` rings at the alarm volume, even in silent mode; another name
is an ordinary channel set on the phone) and `critical_volume` on iOS.
Notifications are stacked by camera, by rule or in a single group
(`notification_group`; `group` key, `frigate-<camera>`, `frigate-rule-<rule
name>` or `frigate`). One notification per instance, review and phone
(same `tag`). Sends leave after the state is saved, through the send script
described below.

| Transition | Result |
|---|---|
| Nothing sent → rule allowed | First send, even late |
| Normal → priority | One new ring per review and phone (`renotify_on_priority`) |
| Priority → normal | Never a sound; quiet update if enabled |
| Content changed | Quiet update (`silent_updates`, `min_update_interval`); duplicates ignored |
| Every relevant object marked | Withdrawn (exclusion on, no other rule keeps it) |
| Mark removed afterwards | Examined again, sent again |

**Touch and buttons**: touching the notification opens the `review_url` page
in the app when it is set; otherwise the exact review's animated preview,
served by HA's Frigate integration, which the app hands to the browser (Safari
on an iPhone, real test on 15/12). The buttons are named "Live" and "Video" by default
(`live_button_label`, `video_button_label`).
The Video button exists only when `review_url` is set and touching opens
something else (`tap_action` set to `live` or `none`); that field accepts `{camera}`,
`{review_id}` and `{client_id}`. With Advanced Camera Card, unchanged:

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
iOS's limit; beyond that, `frigate-` followed by an md5 digest).

**Send script**: each send runs in the script
`script.frigate_smart_notifications_send` (`mode: queued`), after the state is
saved. A phone without a notify action (no push, disabled) fails alone, in the
log, without making the other phones ring again. Sends leave in order, but a
slow push relay delays the next ones, by up to 10 s per send (`mobile_app`'s
timeout in Home Assistant 2026.12.2).

## Defaults

| Question | Default | Other options |
|---|---|---|
| Start of the cooldown between notifications | The rule's first effective send for a review; neither updates nor later detections extend it; a withdrawn review (all marked) does not count | Last detection |
| Two rules at the same level | Content of the first rule of the form's list; critical sound if an allowed rule asks for it | Merge the contents |
| Second priority rise | One priority ring per review and phone; then quiet updates. `renotify_on_priority` off: no second ring | Ring at each rise |
| Days and midnight | The day checked is the day the hours start (22:00-07:00 on Friday covers Saturday 03:00) | Current calendar day |
| Unknown presence | A person unavailable is not in the zone: with "all present", they block the send | Count them present |
| API down with the exclusion | With no answer or confirmation at the deadline, `no_confirmation` decides: `allow_unmarked` (default) sends the alert of an object whose mark is unknown | `suspend`: nothing is sent without a confirmation or an answer (strict) |
| Object not yet in a known review | Wait for the review's message that lists it | Ask the API by object: it answers 404 until Frigate publishes that message, and always for an object no review takes, with a warning in the log each time; it found a review whose messages HA missed |

## Limits

- The MQTT prefix, the API and BP1's mark cannot be derived from the
  instance: an MQTT trigger only takes a limited template and a blueprint
  reads neither Frigate's configuration nor another blueprint's. HA cannot
  detect BP1's scope or mark: the exclusion is chosen by hand; only the
  `on`/`off` state of the chosen BP1 automation is read.
- HA's repeatable form adds, edits, reorders and deletes a rule, but does
  not duplicate it (copy in YAML). A new rule gets every default; a rule
  written in YAML without a key shows it empty while the blueprint applies
  the default. The form also accepts a rule without a phone (`devices: []`).
  Such a rule, or one whose phones' devices were all removed from Home
  Assistant, sends nothing (status `no phone`, test cases R6 and S32) and
  writes a warning in Home Assistant's log at each new review.
- A camera whose entity is unavailable is not notified (the selection is
  never widened).
- Two automations targeting the same phone and review share the
  notification (same `tag`) but each rings.
- Messages missed while the automation was off, its queue full, or Frigate's
  cameras unavailable in Home Assistant are not read again: the review is
  handled at its next message, at the latest its end (presence plus
  `cutoff_time`); if its end was missed too, it is neither notified nor
  hidden. Only a Home Assistant start reads the reviews again (see **After a
  restart**), and only those of the last hour.
- Real iOS (15/12): a test notification opens the `review_url` page in the
  app and the preview in Safari. Still to check on devices, Android included:
  replacement, withdrawal, critical sound and `entity_id:`.
- Android, to check: after the notification is swiped away, a quiet update
  (`alert_once`) creates a new notification that may ring. Untested
  hypothesis; turning `silent_updates` off avoids it.
- Level of proof: tested in a disposable Home Assistant 2026.12.2, with a
  Frigate API simulated from Frigate 0.18.4's code, simulated phones and BP1
  simulated by its messages ([tests](testing.md));
  no real Frigate, no real coupled BP1, no real phone.
