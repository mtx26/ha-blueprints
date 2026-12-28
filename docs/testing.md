# Testing

Every blueprint is tested in a disposable Home Assistant. Nothing touches a
real installation: internal Docker network, no published port, no real phone,
no AI provider. Containers, volumes and the network are removed on exit.

## Run

You need Docker, and PyYAML for the static checks.

```sh
python tests/check_static.py                       # blueprint inputs and mode, fixtures, BP1 package (no Docker)
shellcheck -S warning tests/*.sh tests/bp2/*.sh    # test scripts
tests/run.sh                                       # BP1: every group, then the MQTT outage (a few minutes)
tests/run.sh api,scope                             # BP1: some groups (contract, api, scope, consumer, reload, activity, outage)
tests/run.sh not:api,scope                         # BP1: every other group
tests/run.sh real                                  # BP1 against a real disposable Frigate 0.18.4
tests/run_bp2.sh unit                              # BP2 decision table, no network (seconds)
tests/run_bp2.sh e2e                               # BP2 scenarios in a real Home Assistant (several minutes)
tests/run_bp2.sh all [output dir]                  # both
PART=1/3 tests/run_bp2.sh e2e                      # the first third of the BP2 scenarios
BLUEPRINT=<other version> ONLY=S22,S23 tests/run_bp2.sh e2e   # replay some scenarios on another BP2 file
tests/bp2/ui_form.sh <playwright-core dir> [output dir]       # screenshots of the BP2 and BP1 forms
tests/run_routine.sh [output dir]                  # daily routine scenarios on a moved clock (a few minutes)
BLUEPRINT=<other version> tests/run_routine.sh     # replay them on another daily routine file
```

CI (`.github/workflows/ci.yml`) runs on every pull request and every push to
`main`:

| Job | Runs |
|---|---|
| `static` | `tests/check_static.py` and shellcheck |
| `bp1-parts` | `tests/run.sh`, its groups shared between three jobs |
| `bp2-parts` | `tests/run_bp2.sh all`, its scenarios shared between three jobs |
| `bp1`, `bp2` | Nothing: the checks required before a merge, green when every part is |
| `routine` | `tests/run_routine.sh` |

`tests/bp2/ui_form.sh` runs by hand only. It needs a `playwright-core`
directory and the `mcr.microsoft.com/playwright:v1.49.1-noble` image.

### Images and downloads

| Image | Default | Override |
|---|---|---|
| Home Assistant | `ghcr.io/home-assistant/home-assistant:2026.12.2` | `HA_IMAGE` |
| Mosquitto | `eclipse-mosquitto:2.1.2`, pinned by digest | `MQTT_IMAGE` |
| Frigate, for `tests/run.sh real` | `ghcr.io/blakeblackshear/frigate:0.18.4` | `FRIGATE_IMAGE` |

On its first run, `tests/run.sh` downloads two files pinned by SHA-256 into
`tests/.cache/`: the Frigate integration 5.16.0 and `hass-web-proxy-lib`
0.0.8. Dependabot does not update these pins: bump them by hand.

Each run creates an `--internal` Docker network (`bp1-test-<pid>` or
`$BP1_RUN`, `bp2-<pid>` or `$BP2_RUN`, `routine-<pid>` or `$ROUTINE_RUN`). Only the first download and
`docker pull` reach the Internet.

### Outputs

- **BP1**: `mqtt-trace.txt`, the trace of the test broker (UTC time, QoS,
  retain as published, topic, payload with the AI text replaced by its
  length). It goes to `$BP1_OUT`, or to a temporary directory printed at the
  end. CI keeps one per job, the `bp1-mqtt-trace-*` artifacts.
- **BP2**: `decisions.md` (the decision table, with its rows worded in French),
  `rows.json`, `journal.txt` (MQTT messages, API calls and sends,
  timestamped), `calls.json`, `pushes.json`, `payloads.json` and
  `home-assistant.log`. The script fails if a check fails. It then lists Home
  Assistant's errors, except the expected ones: the Broken phone (500), the
  NoPush phone (no notify action), the missing script of S25 and the
  missing sensor of S31.
- **Daily routine**: `rows.json`, `pushes.json` (times on the moved clock) and
  `home-assistant.log`. The script fails if a check fails, then lists Home
  Assistant's errors.

## Test doubles

### BP1

- `tests/ha/config/`: minimal Home Assistant configuration, with the
  logbook (camera activity) that `default_config` loads. The script adds
  the blueprint, the Frigate integration and the example package
  [`examples/packages/frigate_api.yaml`](../examples/packages/frigate_api.yaml),
  only pointed at the test instances.
- `tests/ha/custom_components/bp1_test/`: test fixture, never install it
  elsewhere. It creates the MQTT and Frigate entries and simulates two
  Frigate 0.18.4 APIs:
  - `127.0.0.1:5000`, prefix `frigate`, cameras `front`, `garden`, `yard`;
  - `127.0.0.1:5001`, prefix `frigate2`, cameras with the same names `front`
    and `garden`;
  - a control API on `127.0.0.1:5099`.

  The answers follow Frigate 0.18.4's sources and the captures in
  `tests/fixtures/frigate-0.18.4/`: status codes, the `subLabel` body, the
  asynchronous POST and the 5 s nginx cache bypassed by `X-Cache-Bypass`.
  Settings inject faults: POST refused, write visible after n reads, read
  error, description replaced during the check. `GET /api/review/event/{id}`
  stays simulated and logged: every case checks that BP1 never calls it. The
  fixture also records every logbook entry and issues a token for Home
  Assistant's REST API (`GET /api/logbook`).
- `tests/scenarios.py`: driver run in the Home Assistant container. It
  publishes `tracked_object_update` messages and checks, for each case, the
  reads, the POSTs, the final sub label and the confirmations, and in the
  `activity` group the logbook entries. At each
  confirmation it re-reads Frigate as BP2 would: a confirmation that comes
  before the state is an error. Each confirmation must leave at most 5 s after
  the description, within BP2's 8 s wait. The one exception is the POST with
  no answer (10 s timeout of the `rest_command`). The driver subscribes to `#`
  in MQTT 5 (retain as published) and writes the broker trace.
- `tests/fixtures/contract-26.json`: the synthetic answer set of
  [#26](https://github.com/mtx26/netvue-bridge/issues/26), copied as is. BP2
  replays the same file. The contract is the
  [expected JSON answer](bp1.en.md#expected-json-answer). Its
  `after_review_end` and `review_missing` sequences still expect a
  `review_id`, which BP1 no longer publishes
  ([MQTT contract](bp1.en.md#mqtt-contract-prefixblueprintsobjectsevaluated)):
  the driver checks the mark, the confirmation and that no review is read.

### BP2

- **Frigate**: a fake integration (`tests/bp2/config/custom_components/frigate`,
  camera entities with `client_id` and `camera_name`, two instances) and a
  simulated API (`tests/bp2/runner.py`) that follows Frigate 0.18.4's code:
  `review/{id}`, `event_ids`, the list `review` (unreviewed, over after
  `after` or going on, newest first, cut at `limit`: as measured on a real
  0.18.4), the write `reviews/viewed`, and the 5 s nginx
  cache bypassed by `X-Cache-Bypass: 1`. It can answer 500 to all reads or to
  the next n ones. The driver fails if BP2 looks up a review by object
  (`review/event/{id}`).
- **Phones**: real `mobile_app` entries whose push URL points to the
  simulator: Pixel (Android), iPhone (iOS), Tablet, Broken (answers 500) and
  NoPush (no notify action); and the id of a device removed from Home
  Assistant. The driver reads Home Assistant's log (`home-assistant.log`) to
  check its warnings and errors.
- **BP1**: `{prefix}/blueprints/objects/evaluated` messages of the
  [contract](bp1.en.md#mqtt-contract-prefixblueprintsobjectsevaluated)
  published by BP1 ([#34](https://github.com/mtx26/netvue-bridge/issues/34))
  and read by BP2 ([#25](https://github.com/mtx26/netvue-bridge/issues/25)),
  and sub labels set in the simulated API. A stand-in automation plays BP1 for
  the `on`/`off` state.
- **Packages**: the documented files
  ([`examples/packages/frigate_smart_notifications.yaml`](../examples/packages/frigate_smart_notifications.yaml)
  and the second instance example, without BP1's package). Only Frigate's
  address is replaced.
- **[#26](https://github.com/mtx26/netvue-bridge/issues/26) contract**:
  `tests/fixtures/contract-26.json` (v4), replayed in compact and spaced
  variants.

### Daily routine

- **Clock**: Home Assistant runs through `tests/routine/clock.py`, which
  shifts its wall clock (`time.time`, `dt_util.now`, `dt_util.utcnow`) by an
  offset kept in `/config/.test_clock`, so the shift survives a restart. The
  runner moves it to a reminder time, to just before midnight or across a
  restart, then reloads the automations so that their triggers follow.
- **Harness**: `tests/routine/config/custom_components/routine_test`, a test
  integration answering `POST /api/routine_test` without authentication, on
  the internal network only: states, events, actions, clock, restart.
- **Phones**: real `mobile_app` entries, Pixel and iPhone, whose push URL
  points to the runner.
- **To-do list**: a real Local To-do list, `todo.routines`; people Alice and
  Bob follow `device_tracker` states set by the runner.

### Static checks

`tests/check_static.py` needs no Docker. For every file in `blueprints/`, it
checks the `automation` domain, that every declared input is used and every
used input is declared (sections included), and `mode: queued`. It also parses
the JSON fixtures and checks that BP1's example package defines the two
`frigate_api_*` commands.

## Capability matrix

Home Assistant 2026.12.2, Frigate integration 5.16.0, Frigate 0.18.4, unless
stated. Shared by BP1 and BP2
([#41](https://github.com/mtx26/netvue-bridge/issues/41)).

| Capability | Result | Proof | Fallback |
|---|---|---|---|
| `config_entry` selector filtered on `frigate` | Accepted by the blueprint; gives the `entry_id` | Test automations with `frigate_instance` | — |
| Entity selector `integration: frigate`, `domain: camera`, multiple | Accepted; list of entities | BP1 `scope` group | — |
| `config_entry_id(entity)` (filter and function) | Gives the owning instance; `None` for an unknown entity | Mixed selection, instance derived (`bp1_contract` without an instance) | — |
| `integration_entities('frigate')` | Every entity of every instance, filtered by instance afterwards | Empty selection, camera added, entity id changed | — |
| `camera_name` attribute | Technical name; missing when the entity is unavailable (Frigate offline or `camera_fps` at 0) | Instance unavailable | Objects not processed |
| `client_id` attribute | Frigate's `mqtt.client_id`, not the prefix nor the entry | `cameras:` output of the driver | — |
| MQTT prefix of an instance in a template | Not available: the integration keeps it in `hass.data` | Code of 5.16.0 | `mqtt_prefix` input; a wrong pairing gets a 404 and writes nothing |
| Integration action to read an event or a review, or to write a sub label | None: only `export_recording`, `favorite_event`, `ptz`, `create_event`, `end_event`, `review_summarize` | `services.yaml` of 5.16.0 | `rest_command` in the example packages |
| `logbook.log` with `entity_id` | Entry in that entity's activity. `name` and `message` must be strings (`None` refused, even with `continue_on_error`); the message is not rendered as a template | Logbook `services.py` and `CONFIGURATION_ERRORS` of `helpers/script.py`; BP1 `activity` group: logbook event, `GET /api/logbook?entity=` | Data passed as one rendered dict, which keeps `None`, `123`, `True` as text; `camera_activity` off without the logbook |
| `rest_command` with `response_variable` | `status` and `content` (decoded JSON). HTTP ≥ 400 raises no exception, with a warning. A timeout or a failed connection raises an exception, caught by `continue_on_error` | BP1 `api` and `real` groups | — |
| Templated action name (`rest_command.{{ api }}_event`) | Accepted | Every BP1 group | — |
| Fresh read of Frigate's API | nginx caches JSON answers for 5 s | `nginx.conf` of the 0.18.4 image; a `real` run without the header judged stale descriptions; BP1 `api` group and S21 check the header | `X-Cache-Bypass: 1` header |
| Frigate API (0.18.4 code) | `review`, `event_ids`; never `review/event`, which answers 404 until the review has published the object; `POST reviews/viewed` (`hide_outside_hours`), whose status is kept per user; `review?reviewed=0&after=&limit=` after a start: `after` compares the end time, and `reviewed=0` keeps the unreviewed ones (`reviewed=1` the reviewed ones only) | Simulator, S10, S14, S21, S29, S18; list filters read on a real 0.18.4 | BP2 is not tested against a real Frigate |
| Delay before a `sub_label` POST applies | 0.3 to 0.5 s measured | BP1 `real` group | Bounded re-reads |
| BP1 active, seen from BP2 | The automation's `on`/`off` state, through an entity selector; its scope is not readable | S20 | Mark typed in both BP1 and BP2 |
| Mark shared by BP1 and BP2 | Same value typed in `false_positive_label` of both; BP2 excludes only its own mark | BP1 `scope` (writes `faux_positif`), S27 (BP2 set to `faux_positif` excludes it, BP2 set to `false_positive` does not) | — |
| Persistence of queued runs | None: stopping the automation empties the queue, and so does a restart (not replayed) | BP1 `reload` group | No catch-up (v1 choice) |
| Collapsible input sections | BP2: "False alarm filter" and "Advanced" collapsed. BP1: "AI verdict exceptions" and "Advanced" collapsed | `ui_form.sh`: fails if a section is missing or not collapsed; then opens BP1's sections (desktop, phone) | — |
| Repeatable `object` selector (`fields`, `multiple`, `label_field`), frontend 20261125.5 | Rules added, edited, reordered, deleted | `ui_form.sh` (rules listed, dialog, new rule with defaults; the dialog's fields are only reported), S19 | No duplication: copy in YAML |
| Defaults of object fields | Applied by the form only | `ui_form.sh` (YAML rule without a key: empty field; new rule: defaults written) | The blueprint applies each default itself |
| Integration's notification proxy (`NotificationsProxyView`, 5.16.0 code) | Image and review preview without login; `/vod/` needs a login | Payload, S15, S26, V1, V2 | "Video" button only with `review_url` (Advanced Camera Card: the camera's latest review, not always the notified one); never an object's clip; not opened on a real phone |
| `mobile_app` (tag, group, `clear_notification`, critical on Android and iOS) | One notification per review and phone | Payload, S03, S11, S15 | Not tested on a real phone |
| `ServiceNotFound`, not caught by `continue_on_error` | Phone without a notify action | S22 (NoPush phone) | Send in `script.frigate_smart_notifications_send`, after the state |
| Numeric id written by the editor | State key | S22 (`id: "1765700000000"`) | Key prefixed with `id_` |
| History (`recorder`) | 16 KB per attribute, 32 KB per event | — | Exclusion in the package |
| Send script in a queue (`mode: queued`) | Order of the sends | S03, S11 (send order); S25 (script missing: stops with an error) | — |
| `tag` length (`apns-collapse-id`, 64 bytes, iOS) | One notification per review | G1, G2 (worst case) | md5 digest beyond 64 bytes |
| `trigger_variables` in an MQTT topic | Prefix per instance | S13 (both ways) | — |
| Trigger-based `template` sensor, restored attributes | State kept across restarts | S17, S18; S31 (sensor missing: stops with an error, before any read) | — |
| `parallel` script and an event | Timer that does not hold the queue | S02, S04, S08; S30 (retry, then the deadline); W6, W7 | A restart drops the timers: the reviews are read again after the start (S17, S18) |
| `homeassistant_started` event as a trigger | Fires when Home Assistant has started, not on an automation reload; the `homeassistant` start trigger fires while the integrations still load | S17, S18 | An integration still retrying its setup has no entity yet, and a template wait on `integration_entities` then never fires: the cameras are polled |

## BP1 coverage

| Group | Cases replayed |
|---|---|
| `contract` | `priority_cases` (rows, key in both lists, default settings, another label `car`) with an empty initial sub label, then `false_positive`; `write_cases`, including another sub label (replaced by a rejection, left otherwise); each in `compact` and `spaced` variants. `structure_cases` with both initial states. `sequences` in both variants, except `provider_down`, whose BP1 expectation ("nothing") has no message to replay; its nearest class, an empty description, is a `structure_cases` row. |
| `api` | nginx cache bypassed; POST visible after 3 reads; POST never visible (ten re-reads); POST refused (403); read error (500); description replaced then evaluated again; existing or not yet saved review never read (no 404 warning); duplicate message; two quick corrections; description replaced before the write is visible; POST applied but answer lost (502 or timeout), with or without a visible write; confirmation at most 5 s after the description. |
| `scope` | Message without a camera; camera outside every scope; two instances with same-named cameras and a custom mark; wrong prefix (404); same id on both instances; mixed selection; no instance; instance unavailable then back; display name changed; entity id changed, with or without a selection; camera added later. Numeric camera name (`123`); marks `True` and `None`; mark with surrounding spaces refused; invalid camera name from MQTT never copied to the log. |
| `consumer` | No subscriber (BP2 absent); confirmation not retained; no error in the log; decision log without the AI text. |
| `reload` | Automation stopped during a check with two descriptions queued: neither is replayed, the next one is processed. Shows that the v1 has no catch-up: a restart empties the queue too. |
| `outage` | Broker stopped while a write is checked: one POST only, the mark stays, then the next description is processed and confirmed after the reconnection. |
| `activity` | One logbook entry per AI answer on the camera entity, with its friendly name. #26 `structure_cases` (BP2's text, or no entry where BP2 keeps its classic text) and `bp2_cases` in both variants. JSON with a description and plain text (trimmed); JSON without a description, empty or blank description: no entry. Read error (500): no entry, marking unchanged. A forged MQTT description: the saved one is written. Description over 1000 characters: cut at 1000. Descriptions `None`, `123`, `True` and template syntax kept as text. Camera outside every scope, invalid id, refused configuration: no entry. Message without a camera: entry on the camera the read confirmed. Homonymous camera on instance 2; display name changed. Option off, read ok or failing: no entry. Listed once in the camera's activity through `GET /api/logbook`. The decision table rows also check the marking; `contract` covers it for the #26 rows. |
| `real` | Real Frigate 0.18.4: rejection marked, checked and confirmed; repeated verdict; string `"true"`; free text; acceptance that removes the mark; another sub label left by an acceptance, then replaced by a rejection; unknown id (404); one activity entry per answer, none for an unknown id. |

## BP2 decision table (controlled clock)

Rendered by Home Assistant 2026.12.2's template engine
(`tests/bp2/test_decide.py`, which writes this table to `decisions.md`). Send
kinds: `send` = ring, `ring` = new ring for a priority rise, `update` = quiet
update, `withdraw` = withdrawal. Rows are grouped: wait (W), BP1 filter (B),
cooldown (D), hours (H), presence (P), rules (R), transitions (T),
corrections (X), #26 set (C).

| Case | Time | Situation | Sends (phone, kind, level) | Rule status | Expected |
|---|---|---|---|---|---|
| W1 | 0 s | review without a description, waiting for the AI | nothing | waiting | wait, timer at 8 s |
| W2 | 5 s | update without a description | nothing | waiting | deadline unchanged (8 s) |
| W3 | 8 s | deadline, no description (provider_down) | pixel send (normal) | allowed | classic alert |
| W4 | 3 s | description received | pixel send (normal) | allowed | immediate send with the text |
| W5 | 0 s | AI wait turned off | pixel send (normal) | allowed | immediate send |
| W6 | 1 s | API answer after a failed read (retry armed at 2 s) | nothing | waiting | retry kept (2 s), deadline not armed |
| W7 | 2 s | the retry fires, still no description | nothing | waiting | timer armed at 8 s |
| B1 | 3 s | filter on, description without a confirmation | nothing | waiting | wait |
| B2 | 5 s | BP1 confirmation, object not marked | pixel send (normal) | allowed | send |
| B3 | 8 s | BP1 absent, no_confirmation = allow_unmarked | pixel send (normal) | allowed | send |
| B4 | 8 s | BP1 absent, no_confirmation = suspend | nothing | held | held |
| B5 | 5 s | object marked and confirmed | nothing | rejected | nothing |
| B6 | 8 s | filter on, no API answer (object missing) | pixel send (normal) | allowed | never a rejection; no_confirmation |
| B7 | 3 s | filter on, API down (attempts used up), confirmation received, no AI wait | nothing | held | held, timer at 8 s |
| B8 | 8 s | same review at the deadline | pixel send (normal) | allowed | send (no_confirmation) |
| D1 | 0 min | camera A, rule with a 10 min cooldown | pixel send (normal) | allowed | send |
| D2 | 9 min | camera B, same rule | nothing | delay | limited |
| D3 | 11 min | camera B | pixel send (normal) | allowed | send |
| D4 | 9 min | update of the current review | pixel update (normal) | allowed | refresh |
| D5 | 9 min | cooldown per camera, camera B | pixel send (normal) | allowed | send |
| D6 | 2 min | cooldown per object type: car after person | pixel send (normal) | allowed | send |
| D7 | 2 min | cooldown per object type: another person | nothing | delay | limited |
| D8 | 2 min | delivery (priority) during the cooldown | pixel send (priority) | allowed | priority send |
| D9 | 2 min | priority that does not skip the cooldown | nothing | delay | limited |
| D10 | 1 min | after a withdrawn review (all marked) | pixel send (normal) | allowed | send |
| H1 | 2026-12-11 23:00 | 22:00-07:00, Friday only: Friday 23:00 | pixel send (normal) | allowed | send |
| H2 | 2026-12-12 03:00 | 22:00-07:00, Friday only: Saturday 03:00, range started on Friday | pixel send (normal) | allowed | send |
| H3 | 2026-12-12 07:00 | 22:00-07:00, Friday only: Saturday 07:00, end excluded | nothing | hours | blocked (hours) |
| H4 | 2026-12-12 23:00 | 22:00-07:00, Friday only: Saturday 23:00 | nothing | hours | blocked (hours) |
| H5 | 2026-12-11 03:00 | 22:00-07:00, Friday only: Friday 03:00, range started on Thursday | nothing | hours | blocked (hours) |
| H6 | 2026-10-24 23:30 | 22:00-07:00, Friday only: Saturday before the clock change | nothing | hours | blocked (hours) |
| H7 | 2026-10-25 02:30 CET | clock change, Saturday checked | pixel send (normal) | allowed | send |
| H8 | 2026-03-29 03:30 CEST | change to summer time, Saturday checked | pixel send (normal) | allowed | send |
| H9 | Saturday 05:00 | start = end, Saturday checked | pixel send (normal) | allowed | whole day |
| H10 | Saturday 12:00 | delivery outside the hours | pixel send (priority) | allowed | priority send |
| H11 | 23:00 | hours written without quotes (22:00:00 read as seconds) | pixel send (normal) | allowed | range respected, send |
| H12 | 12:00 | same hours, outside the range | nothing | hours | outside the hours |
| H13 | Saturday 12:00 | delivery outside the hours, priority that does not skip the hours | nothing | hours | blocked (hours) |
| H14 | Saturday 12:00 | `hide_outside_hours`: ended outside the hours | nothing | hours | marked reviewed |
| H15 | Saturday 12:00 | `hide_outside_hours`: delivery outside the hours (priority) | pixel send (priority) | allowed | not marked |
| H16 | Friday 23:00 | `hide_outside_hours`: ended within the hours | pixel send (normal) | allowed | not marked |
| H17 | Saturday 12:00 | `hide_outside_hours`: going on outside the hours | nothing | hours | not yet marked |
| H18 | Saturday 12:00 | `hide_outside_hours`: already marked | nothing | hours | marked once only |
| H19 | Saturday 12:00 | option off | nothing | hours | not marked |
| H20 | Saturday 12:00 | `hide_outside_hours`: AI description awaited | nothing | waiting | not yet marked |
| H21 | Saturday 12:00 | `hide_outside_hours`: another rule for another camera | nothing | hours, no match | marked reviewed |
| H22 | Saturday 12:00 | `hide_outside_hours`: another rule notifies | pixel send (normal) | hours, allowed | not marked |
| H23 | Saturday 12:00 | `hide_outside_hours`: notified within the hours, ended after them | nothing | hours | not marked |
| H24 | Friday 23:05 | read again after a start, ended within the hours 5 min before | nothing | late | not marked, nothing sent |
| H25 | Saturday 12:00 | read again outside the hours, ended within the hours (hours of its end) | nothing | late | not marked, nothing sent |
| H26 | Friday 23:00 | read again within the hours, ended outside the hours (hours of its end) | nothing | hours | marked reviewed |
| P1 | - | "person present" required, Alice at home | nothing | presence | blocked (presence) |
| P2 | - | delivery, Alice at home | pixel send (priority) | allowed | priority send |
| P3 | - | Alice unavailable | pixel send (normal) | allowed | send (unknown = absent) |
| P4 | - | "at least one present" in zone.work, Bob at work | pixel send (normal) | allowed | send |
| P6 | - | delivery, Alice at home, priority that does not skip presence | nothing | presence | blocked (presence) |
| P7 | - | "at least one away", Alice at home, Bob away | pixel send (normal) | allowed | send |
| P8 | - | "at least one away", Alice and Bob at home | nothing | presence | blocked (presence) |
| R1 | Friday | blocked rule (Monday) + allowed rule | pixel send (normal) | hours, allowed | sent by the allowed rule |
| R2 | - | two rules at the same level | pixel send (normal) | allowed, allowed | content of the first, critical sound of the second |
| R3 | Friday | Pixel allowed, Tablet blocked (Monday) | pixel send (normal) | allowed, hours | Pixel only |
| R4 | - | mixed review, person marked, priority car outside the rule | nothing | rejected | nothing |
| R5 | - | marked object with delivery + another person | pixel send (normal) | allowed | normal level |
| R6 | Friday | rule without a phone (`devices: []`) + allowed rule | pixel send (normal) | no phone, allowed | status no phone, sent by the other |
| R7 | 0 s | normal rule first + priority rule, same phone | pixel send (priority) | allowed, allowed | priority level, content of the priority rule |
| R8 | - | disabled rule (critical) + allowed rule | pixel send (normal) | no match, allowed | sent by the allowed rule only |
| R9 | - | disabled rule alone | nothing | no match | nothing |
| T1 | 0 s | normal description | pixel send (normal) | allowed | send |
| T2 | 10 s | priority rise (delivery) | pixel ring (priority) | allowed | ring |
| T3 | 20 s | same description again | nothing | allowed | nothing |
| T4 | 30 s | back to the normal level | pixel update (normal) | allowed | update |
| T5 | 40 s | second priority rise | pixel update (priority) | allowed | update |
| T7 | 10 s | rise, ringing again turned off | pixel update (priority) | allowed | quiet refresh |
| T10 | 1 s | change less than 2 s later | nothing | allowed | postponed to 2 s |
| X1 | 60 s | late correction, one person of two marked | pixel update (normal) | allowed | kept |
| X2 | 90 s | both people marked | pixel withdraw | rejected | withdrawal |
| X3 | 90 s | incomplete API answer | pixel update (normal) | allowed | kept |
| X4 | Friday | people all marked, car of another rule outside its hours | nothing | rejected, hours | kept |
| X5 | 90 s | standalone mode, all marked | pixel update (normal) | allowed | kept |
| C1 | - | #26 case 1 (filter): `{"description": "Passage", "person": true}` | pixel send (normal) | allowed | eligible, normal level |
| C2 | - | #26 case 2 (filter, object marked): `{"description": "Ombre", "person": false}` | nothing | rejected | object skipped (marked) |
| C3 | - | #26 case 3 (standalone, object marked): `{"description": "Ombre", "person": false}` | pixel send (normal) | allowed | eligible (standalone mode ignores marks) |
| C4 | - | #26 case 4 (filter): `{"description": "Incertain", "person": "true"}` | pixel send (normal) | allowed | eligible, normal level; the string is not converted |
| C5 | - | #26 case 5 (filter, object marked): `{"description": "Dépôt", "person": false, "delivery": true}` | nothing | rejected | skipped, no priority from this object |
| C6 | - | #26 case 6 (filter): `{"description": "Dépôt", "person": false, "delivery": true}` | pixel send (priority) | allowed | eligible, priority level |
| C7 | - | #26 case 7 (filter): `{"description": "Colis", "delivery": "true"}` | pixel send (normal) | allowed | eligible, normal level (string) |
| C8 | - | #26 case 8 (filter): `{"description": "Quelqu'un"}` | pixel send (normal) | allowed | eligible, normal level |
| C9 | - | #26 case 9 (filter): `Une personne passe.` | pixel send (normal) | allowed | eligible, text shown, normal level |

Checks outside the table, in the same script:

- `V1`: without `review_url`, only the "Live" button; touching opens the
  review's preview.
- `V2`: the "Video" button opens the camera's reviews page.
- `V3`: touching opens the live view; the "Video" button opens the reviews
  page.
- `V4`: with the "Live" button off and no `review_url`, no button; touching
  still opens the review's preview.
- `M1` to `M4`: description hidden (the objects replace it), image hidden (no
  `image` key), a custom sound that is not critical, and the `{objects}`,
  `{description}` and `{level}` placeholders of the message.
- `L1` to `L6`: button labels, `{level}` names, `object_names` (a label not
  listed keeps its name; each label is named when the API did not answer),
  `android_channel` and `critical_volume`, their defaults, and the three
  `notification_group` values.
- `N1` to `N6`: a recognised name in the automatic title, also with two people
  of whom one is unknown; never BP1's mark; `show_names` off; `{names}` in a
  custom title; a name that comes late updates quietly; a known name still
  rings.
- `G1`: short `tag`, with the last 8 characters of the instance.
- `G2`: worst case, a `tag` of 64 bytes at most.
- `T6`: a priority is critical when the rule asks for it.
- `T8` and `T9`: with `silent_updates` off, no ordinary update, but a
  priority rise still rings.
- `S1` to `S8`: the eight `structure_cases` of the #26 set (text shown).

## BP2 end-to-end scenarios

Real Home Assistant 2026.12.2, Mosquitto, simulated Frigate API and simulated
Companion phones (`tests/bp2/runner.py`). S17 to S19 run last, because they
restart Home Assistant. Send kinds: `ring`, `critical` (critical ring),
`update` (quiet update), `withdraw`. Times count from the start of the
scenario.

| Scenario | Criteria | Sends (time, phone, kind) | Rule status |
|---|---|---|---|
| S00 Import: automations and examples loaded | #35 #36 import, input validation | {"bp1_stub": "on", "std": "on", "excl": "on", "excl_mark": "on", "1765700000000": "on", "example_standalone": "off", "example_with_object_filter": "off"} | |
| S01 Description at 3 s, no filter | #37 #25 single deadline | 3.0 s Pixel ring; 3.0 s iPhone ring; 3.0 s Broken ring | allowed, no match |
| S02 AI provider absent (provider_down) | #26 provider_down, no-AI mode, 8 s | 8.1 s Pixel ring; 8.1 s iPhone ring; 8.1 s Broken ring | allowed, no match |
| S03 MQTT duplicates and priorities | #39 normal → priority → duplicate → normal → priority | 0.0 s Pixel ring; 0.0 s iPhone ring; 0.0 s Broken ring; 3.0 s Pixel critical; 3.0 s iPhone critical; 3.0 s Broken critical; 7.0 s Pixel update; 7.0 s iPhone update; 7.0 s Broken update; 10.0 s Pixel update; 10.0 s iPhone update; 10.0 s Broken update | allowed, no match |
| S04 Updates less than 2 s apart | #25 min_update_interval | 0.0 s Pixel ring; 0.0 s iPhone ring; 0.0 s Broken ring; 3.0 s Pixel update; 3.0 s iPhone update; 3.0 s Broken update; 5.1 s Pixel update; 5.1 s iPhone update; 5.1 s Broken update | allowed, no match |
| S05 Detection promoted to alert | #25 detection to alert | 2.0 s Pixel ring; 2.0 s iPhone ring; 2.0 s Broken ring | allowed, no match |
| S06 Shared cooldown: 0, then 9 min, then 11 min | #38 two cameras, controlled clock | 6.1 s Tablet ring | no match, allowed |
| S07 Filter on: description at 3 s, BP1 confirmation at 5 s | #25 clock, #34 contract | 5.0 s Pixel ring | allowed |
| S08 Filter on, BP1 absent | #25 default no_confirmation, 8 s | 8.1 s Pixel ring | allowed |
| S09 Filter on, object marked and confirmed | #26 bp2_cases rejected | nothing sent | rejected |
| S10 Reverse order: confirmation and description before the review | #37 object not yet in a published review, no review read | 2.0 s Pixel ring | allowed |
| S11 Late correction after the end: withdrawal per phone | #26 after_review_end, #39 withdrawal | 0.1 s Pixel ring; 3.0 s Pixel update; 5.0 s Pixel withdraw; 7.0 s Pixel ring | allowed |
| S12 Standalone mode: mark ignored, never a withdrawal | #26 bp2_cases exclude_marked false | 0.0 s Pixel ring; 0.0 s iPhone ring; 0.1 s Broken ring; 2.0 s Pixel update; 2.0 s iPhone update; 2.0 s Broken update | allowed, no match |
| S13 Same camera on two instances, both ways (a person on instance b: only b's automation sends) | #37 two instances, same-named cameras | 0.1 s Pixel ring; 0.1 s iPhone ring; 0.1 s Broken ring | allowed, no match |
| S14 Frigate API down | #40 API down, bounded retries (5 attempts at most, then the classic alert at 8 s) | 8.1 s Pixel ring; 8.1 s iPhone ring; 8.1 s Broken ring | allowed, no match |
| S15 Companion payloads | #39 tag, exact review, buttons | 0.0 s Pixel critical; 0.1 s iPhone critical; 0.1 s Broken critical | allowed, no match |
| S16 #26 set: compact and spaced variants | #26 bp2_cases, structure_cases | 18 bp2_cases + 8 structure_cases | |
| S17 Before a restart: sends, waits in progress, ends missed | #35 #39 state kept, ha-blueprints#34 | 0.1 s Pixel ring; 0.1 s iPhone ring; 0.2 s Broken ring; two reviews still wait for the AI (8 s and 60 s); the reviews Home Assistant will miss exist in the simulated API only | allowed, no match |
| S18 After the restart: reviews read again from Frigate | #35 #39 state kept, ha-blueprints#34 resumption | one list read per automation, past the cache; an alert ended outside the hours, kept or never seen, marked reviewed once; one already reviewed and one over for 2 h not read again; over for 5 min within the hours: nothing sent, with a new description or at its deadline; the interrupted 8 s wait notified without a new message, the 60 s one at its deadline; no second ring at the next messages | late, no match (the review over for 5 min) |
| S19 Edit one rule, then reload | #35 #36 edit, reload | 1.2 s Pixel ring; 1.2 s iPhone ring; 1.2 s Broken ring | allowed, no match |
| S20 BP1 automation turned off: exclusion paused | #35 #41 BP1 detection (on/off state) | 0.1 s Pixel ring | allowed |
| S21 Frigate's nginx cache (5 s) | every BP2 read sends X-Cache-Bypass; the simulated cache serves a stale answer without it | reads only | |
| S22 Numeric id, phone without notify | numeric automation id, phone without a notify action | 0.0 s Pixel ring | allowed |
| S23 More than 30 reviews, old unknown review | cap of 30 reviews, unknown review already over | 0.1 s Pixel ring; 0.1 s iPhone ring; 0.1 s Broken ring | allowed, no match |
| S24 Camera named "5" | numeric camera names | 0.0 s Pixel ring | allowed |
| S25 Send script missing | send script missing: stops with an error | nothing sent | |
| S26 BP1 confirmation during a detection, then promotion | #37 confirmation kept until the promotion | 2.1 s Pixel ring | allowed |
| S27 Custom mark shared with BP1 | #41 mark `faux_positif` in BP1 and BP2 | 0.2 s Pixel ring (automation set to false_positive); nothing on Tablet (set to faux_positif), even after 8 s | rejected |
| S28 BP1 confirmation before the description message | #37 confirmation, then description | 2.1 s Pixel ring (at the confirmation, before the description at 4 s); marked object: nothing | allowed |
| S29 Alerts outside the hours marked reviewed in Frigate | ha-blueprints#16 `hide_outside_hours` | nothing sent; one `reviews/viewed` write at the end, none while going on or at a later message; the delivery (priority) rings and is not marked | hours |
| S30 Frigate API read failed, then the deadline | read retried at 2 s, then the 8 s deadline | 8.4 s Pixel ring; 8.4 s iPhone ring; 8.4 s Broken ring | allowed, no match |
| S31 State sensor missing | state sensor missing: stops at once with an error | nothing sent, no API read | |
| S32 Rule whose phones were removed | rule without a registered phone: a warning in the log | nothing sent; one warning naming the rule, not repeated at the review's next message | no phone |

Issue numbers in this table refer to
[netvue-bridge issues](https://github.com/mtx26/netvue-bridge/issues).

## Daily routine scenarios

`tests/run_routine.sh`, one automation per routine, created from the
blueprint in `automations.yaml`:

| Check | Expected |
|---|---|
| fixed time | One push per phone at the time, standard payload (`title`, `message`, `data.tag`, `data.group`, a Done action carrying the date) |
| item created | The missing item is added, to do |
| texts from the form | Title, message, button label and group from the inputs |
| weekday filter, end time, presence off, already done, extra condition false | The automation runs at the time and sends nothing |
| extra condition true | One push |
| wake-up + N | Nothing at the fixed time; one push at the first minute after the wake-up time + 30 min |
| midnight reset | A ticked item is back to do at 00:00 |
| done action | Yesterday's button and another routine's button tick nothing; today's ticks the item |
| ticked | Done on one phone, or the item ticked in the list: the reminder is withdrawn from both phones, another routine's stays. A deleted item is not created again |
| restart catch-up | Missed while stopped: one push after the start; already reminded or past the end time: none; a second restart: none |
| missed midnight | Stopped over midnight: the item is reset at the start, no reminder |

## Not covered

- Real phones, Android or iOS: replacement by `tag`, withdrawal, critical
  sound, `entity_id:` and opening the (authenticated) video remain to check
  on devices.
- Real AI answers, from a local model or a remote provider: the answers are
  synthetic (#26).
- Home Assistant versions older than 2026.12.2, down to each blueprint's
  `min_version`.
- A real Frigate for BP2: its API is simulated from Frigate 0.18.4's code,
  and the Frigate integration is a fake.
- BP1 and BP2 together in the same Home Assistant: BP2 simulates BP1 by its
  messages and marks.
- Importing a blueprint through Home Assistant's UI: the tests copy it into
  the configuration.
- The daily routine's Done button pressed on a real phone: the tests fire
  the `mobile_app_notification_action` event the Companion app sends.
- A real Home Assistant restart for BP1: stopping the automation stands in
  for it (`reload` group).
- A Frigate write applied more than 5 s after the POST.
- The camera's activity as the frontend draws it (more-info dialog): the
  tests check the logbook event and the REST API, not the rendering.
- The controlled clock covers only the decision table. End-to-end delays
  (10 min) are replayed by shifting the kept state.
