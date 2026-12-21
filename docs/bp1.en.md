# Frigate – AI false alarm filter (BP1)

Blueprint: [`blueprints/automation/frigate_false_positive_filter.yaml`](../blueprints/automation/frigate_false_positive_filter.yaml)

This automation blueprint reads the JSON verdict that Frigate's AI saves for each tracked object. It sets or removes the `false_positive` sub label, checks the write, then publishes an MQTT confirmation. It also writes each AI sentence in the camera's activity. It sends no notification. It works without Netvue Bridge and without the notification blueprint (BP2).

## Requirements

| Item | Tested version | Purpose |
|---|---|---|
| Home Assistant | 2026.12.2 | Declared `min_version`: 2025.4 (variable scoping), untested |
| Frigate integration (Marketplace, formerly HACS) | 5.16.0 | Instance and camera selectors |
| MQTT in Home Assistant | — | Same broker as Frigate |
| Activity (logbook) in Home Assistant | — | Part of `default_config`; receives the AI sentence (`camera_activity`) |
| Frigate | 0.18.4 | Per-object AI descriptions as JSON (see below) |
| `rest_command` package | [`examples/packages/frigate_api.yaml`](../examples/packages/frigate_api.yaml) | Reads the event, writes the sub label |

The Frigate integration has no action to read an event or change its sub label. The `rest_command` package is therefore required, in YAML, once per Frigate instance.

1. Copy the package into `config/packages/`. Enable packages in `configuration.yaml` (`homeassistant: packages: !include_dir_named packages`).
2. Replace `http://frigate.example:5000` with Frigate's internal address, reachable from Home Assistant only. For a second instance, duplicate the block under another name prefix, for example `frigate2_api_`.
3. Restart Home Assistant.
4. Import the blueprint (button below, or **Settings › Automations & scenes › Blueprints › Import blueprint** with `https://github.com/mtx26/ha-blueprints/blob/main/blueprints/automation/frigate_false_positive_filter.yaml`), then create an automation.

[![Import the blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmtx26%2Fha-blueprints%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Ffrigate_false_positive_filter.yaml)

Frigate's port 5000 is unauthenticated and must stay internal. Port 8971 needs a short-lived JWT that `rest_command` cannot renew. The read command sends `X-Cache-Bypass: 1`. Without that header, Frigate 0.18.4's nginx serves JSON answers up to 5 s old, and BP1 would judge a stale description or mark.

### Frigate side

Frigate owns the provider, model, prompt and JSON schema. Each answer must follow the [expected JSON answer](#expected-json-answer). AI setup in Frigate and a prompt example: [AI descriptions in Frigate](frigate-ai.md); synthetic answer set: [#26](https://github.com/mtx26/netvue-bridge/issues/26) and [`tests/fixtures/contract-26.json`](../tests/fixtures/contract-26.json).

### Expected JSON answer

Contract shared by BP1 and BP2. Frigate saves the AI's answer as the object's description. The blueprints decide from its booleans, never from the sentence.

| Field | Read by | Meaning | Missing or invalid |
|---|---|---|---|
| `description` (string, required) | BP1, BP2 | Sentence shown in the notification (BP2) and in the camera's activity (BP1) | Answer not conforming: BP1 keeps the object; BP2 shows only the objects, like a classic alert, with no priority |
| Exact Frigate label of the object: `person`, `car`, `dog`… (boolean) | BP1 | `false`: false positive, the object is marked; `true`: the mark is removed | No verdict: the object is kept |
| Keys of `priority_accept_fields` and `priority_reject_fields` (booleans) | BP1 | `true` accepts or rejects the object before its label's verdict | Ignored |
| Keys of a rule's `priority_fields`, `delivery` by default (booleans) | BP2 | `true` makes the notification a priority one | No priority |

- Only JSON booleans count: `"true"`, `1` or `null` count for nothing. Keys are case-sensitive.
- Compact or indented JSON is accepted. Invalid JSON, or JSON inside code fences, does not count: BP1 keeps the object, BP2 keeps the classic alert text. A plain sentence (not JSON) gives no verdict; BP2 and the camera's activity show it as is.
- The MQTT message `{prefix}/tracked_object_update` (type `description`) carries neither the object's label nor its sub label: the blueprints read them from the event (`GET /api/events/{id}`).

## Inputs

The first column is the form's section, the second its label, the third the YAML key. Only the "Frigate" section is open: picking the instance is enough. The other sections are collapsed and their defaults suit a Frigate instance left as installed. Sections do not change the keys: an existing automation stays valid unchanged.

| Section | Form label | Key | Default | Purpose |
|---|---|---|---|---|
| Frigate | Frigate instance | `frigate_instance` | empty | Frigate integration entry. Required when no camera is chosen, otherwise derived from the cameras. |
| Frigate | Cameras (optional) | `cameras` | `[]` | Frigate integration cameras. Empty: every camera of the instance, including ones added later. |
| AI verdict exceptions (optional), collapsed | Never mark when one of these keys is true | `priority_accept_fields` | `[]` | JSON keys: any one at `true` accepts the object (and removes the mark). |
| AI verdict exceptions | Always mark when one of these keys is true | `priority_reject_fields` | `[]` | JSON keys: any one at `true` rejects the object, unless a priority acceptance applies. |
| Advanced, collapsed | MQTT topic prefix | `mqtt_prefix` | `frigate` | The instance's `mqtt.topic_prefix`. |
| Advanced | REST commands name | `api_connection` | `frigate_api` | Name prefix of the instance's two `rest_command`: `<name>_event`, `<name>_sub_label`. Lowercase letters, digits and `_` only. |
| Advanced | Sub label of a false alarm | `false_positive_label` | `false_positive` | Sub label to set. At most 100 characters, not a number, no leading or trailing space. Type the same value in BP2 (`false_positive_label`). |
| Advanced | Write the AI sentence in the camera's activity | `camera_activity` | `true` | One activity entry per AI answer on the Frigate camera entity: see [Activity](#how-it-works). Needs the logbook. |
| Advanced | Log each decision | `debug` | `false` | `info` log line for each decision, without the AI text. Shown with `logger: logs: blueprints: info`. |

Example: [`examples/automation.yaml`](../examples/automation.yaml). Only one automation should mark a given camera.

### Why not a single Frigate field?

Netvue Bridge reads everything from its own server; a blueprint only sees what Home Assistant shows it. Two Home Assistant limits (2026.12.2, Frigate integration 5.16.0) keep the MQTT prefix and the `rest_command` name, collapsed under "Advanced":

1. **A template reads only `domain`, `title`, `state`, `source`, `disabled_by` and `pref_disable_polling` from an integration entry.** Neither Frigate's URL nor its MQTT prefix. The integration keeps the prefix internally and exposes it in no entity attribute (`client_id` is the `mqtt.client_id`, not the prefix).
2. **The Frigate integration has no action to read an event or a review, or to write a sub label.** Its actions: `export_recording`, `favorite_event`, `ptz`, `create_event`, `end_event`, `review_summarize`. Hence the package's `rest_command`, which Home Assistant cannot tie to an instance.

One more `rest_command` could read the prefix from Frigate's `/api/config`, as the integration does. But an MQTT trigger's topic is fixed when the automation loads: it would take a subscription to `+/tracked_object_update` (every prefix on the broker) and one more REST call per message, and the `rest_command` name would still be typed for a second instance. Not adopted: nothing to gain for an instance left at its defaults, which has nothing to change.

## How it works

For each `{mqtt_prefix}/tracked_object_update` message of type `description`:

1. **Scope.** An automation targets one instance. If the cameras come from several instances, or no instance is set, BP1 suspends every read and write and logs a warning. A selected camera that can no longer be found is left out (entity id changed, entity removed or unavailable). The selection is never widened, and a warning names the camera. The technical name comes from the `camera_name` attribute. An unavailable entity has none, so its objects are skipped. The integration marks a camera unavailable while Frigate is offline or the camera receives no frames (`camera_fps` at 0).
2. **Read.** `GET /api/events/{id}` on the instance's connection. BP1 checks the id, the camera and its match with the message before any write. It reads the verdict from `data.description`, the saved version, never from the message, so a late old message judges the latest answer.
3. **Activity.** With `camera_activity` on (default), BP1 writes one entry in the activity (logbook) of the Frigate camera entity that the read confirmed, with the entity's friendly name and the sentence. The sentence comes from `data.description`, the version Frigate saved, never from the MQTT message, so a forged message cannot write in the activity. It is read as BP2 reads it: the `description` string of a JSON object, trimmed, or the trimmed text when it is not JSON and does not start with `{`, `[` or a code fence, cut at 1000 characters. Any other JSON, or an empty description, writes nothing. Nothing is written when the read fails or the identity check stops the run (out of scope, invalid id, refused configuration); the steps below run unchanged.

   | Saved `description` (camera `garden`) | Entry |
   |---|---|
   | `{"description": "A delivery person leaves a parcel.", "person": true, "delivery": true}` | `A delivery person leaves a parcel.` |
   | `A cat crosses the lawn.` | `A cat crosses the lawn.` |
   | `{"person": false}`, `""`, `[...]`, fenced JSON | None |

   For the first row, BP1 runs:

   ```yaml
   action: logbook.log
   data:
     entity_id: camera.garden
     name: Garden # the entity's friendly name
     message: A delivery person leaves a parcel.
   ```
4. **Decision.** First rule that applies:

   | Order | Condition | Decision |
   |---|---|---|
   | 1 | A `priority_accept_fields` key is the boolean `true` | Accept |
   | 2 | A `priority_reject_fields` key is the boolean `true` | Reject |
   | 3 | The key equal to the object's label is `true` or `false` | Accept or reject |
   | 4 | Otherwise, or if the description is not a JSON object with a `description` string | Keep |

   Only JSON booleans count: `"true"`, `1` or `null` count for nothing. Keys are case-sensitive.
5. **Write.**

   | Decision | Sub label | Action |
   |---|---|---|
   | Reject | empty or another value | `POST /api/events/{id}/sub_label` with the mark (another value is replaced) |
   | Accept | the mark | `POST` with `""`, which clears it |
   | Any other case | empty or the mark | Nothing |
   | Accept or keep | another value | Nothing (debug line) |

6. **Verification.** Frigate applies the POST asynchronously, in about 0.3 to 0.5 s on Frigate 0.18.4. BP1 re-reads the event every 0.5 s, at most ten times, until it sees the expected value. Only then does it check that the description did not change, so the next evaluation starts from a mark already applied. A refusal (HTTP 4xx) stops at once. A 5xx error or a missing answer may hide an applied write, so BP1 re-reads in that case too. Processing stops without confirmation and without a new POST if the write never shows or the description was replaced. The new description's message triggers a new evaluation. A write applied more than 5 s after the POST's answer remains uncovered.
7. **Confirmation.** See the contract below.

Runs are queued (`mode: queued`, at most 100). Each run re-reads Frigate and confirms only a state it has read back.

## MQTT contract `{prefix}/blueprints/objects/evaluated`

Contract published by BP1 ([#34](https://github.com/mtx26/netvue-bridge/issues/34)) and read by BP2 ([#25](https://github.com/mtx26/netvue-bridge/issues/25)).

- **Topic**: `{mqtt_prefix}/blueprints/objects/evaluated`, with the instance's prefix (`frigate/blueprints/objects/evaluated` by default).
- **QoS 1, `retain: false`.** A later subscriber receives nothing.
- **Payload**: a JSON object with exactly these two keys.

  ```json
  {"event_id": "1797253886.085976-nid8x7", "camera": "front"}
  ```

  | Key | Type | Meaning |
  |---|---|---|
  | `event_id` | string | Frigate id of the evaluated object |
  | `camera` | string | Frigate camera name, read from the event |

- **No review id.** Frigate 0.18.4 saves which review holds an object only when it publishes that review on `{prefix}/reviews`: at its start, at some changes (for example alert, more objects at once, sub label, first thumbnail) and at its end. An object that joins a review in progress waits for the next one; until then `GET /api/review/event/{id}` answers 404, and it always does for an object no review takes (stationary, outside the required zones). A subscriber that needs the review reads `{prefix}/reviews`, as BP2 does. Earlier versions also sent `review_id`, read with that request, so often `null`; BP2 no longer reads it.

- **When.** After every evaluation whose state is verified in Frigate: mark set or removed then read back, mark already right, unknown verdict, another sub label left by an acceptance or a keep. A late correction after the review ended is confirmed too.
- **Never** when the event is unreadable or out of scope, the POST is refused, the write is not visible after ten reads, or the description changed during verification. The next description is then evaluated and confirmed.
- **Guarantees for the subscriber.** On receipt, reading the event already shows the confirmed state. Messages may be duplicated, arrive before Frigate lists the object in a review, or come several times for one object. They carry no verdict and no AI text. Subscribers re-read Frigate (`GET` with `X-Cache-Bypass: 1`) and compare the sub label with the configured mark.
- BP1 waits for no acknowledgement and adds no delay. Marking works the same without subscribers.

## Limits and defaults

- **MQTT prefix and connection are typed in** for a non-default instance: see [Why not a single Frigate field?](#why-not-a-single-frigate-field). A wrong pairing writes nothing, because an id from another instance gets a 404.
- **BP1 active.** BP1 publishes no presence state. A disabled automation could not clear a retained message, which would then wrongly report BP1 as active. BP2 detects BP1 through an entity selector and reads the automation's `on`/`off` state, not its scope. The mark is typed in both BP1 and BP2.
- **No catch-up (v1 choice).** Restarting Home Assistant, or turning off or editing the automation, empties the queue: the running evaluation and the waiting ones are lost. BP1 does not catch up on a description received while Home Assistant is stopped, or dropped because the queue is full. There is no history scan. The next description of the same object is processed.
- **Sub labels written by Frigate.** Frigate 0.18.4 itself writes `sub_label` for face recognition, known license plates, bird classification, semantic triggers and custom object classification. By the owner's decision ([comment on #34](https://github.com/mtx26/netvue-bridge/issues/34#issuecomment-7701655850)), a rejection replaces that value with the mark: the recognised name is lost on a rejected object, and a later acceptance never restores it (it only removes the mark). Acceptance or keep never touch another value. Face recognition may rewrite the name while the object is tracked: BP1's verification then ends as "write not visible", or the mark stays erased until the next description. The API has no conditional write: a Frigate write between BP1's read and its POST can be overwritten too.
- **Activity.** One entry per message: a repeated message, or two automations on the same camera, write it twice. Frigate's audio transcription, when enabled, publishes the same `description` messages: what is said near the camera then goes to the activity too. The entry is dated when the queued run starts. Without the logbook (no `default_config`), turn `camera_activity` off: otherwise every run stops at `logbook.log` (action not found), before the marking.
- **Log.** `rest_command` logs a warning for any HTTP status ≥ 400, for example the 404 of an event read under another instance's prefix. BP1 logs its own errors.
- **UI.** Selectors and validation are tested by loading the blueprint. The form rendering (sections, collapsed then opened), desktop and phone sizes, is captured by `tests/bp2/ui_form.sh`, which fails if a section is missing or not collapsed.

## Tests

`tests/run.sh` replays the scenarios in a disposable Home Assistant 2026.12.2, with Mosquitto and two simulated Frigate 0.18.4 APIs. Everything runs on an internal Docker network with no published port. `tests/run.sh real` runs the same setup against a real disposable Frigate 0.18.4. Details: [testing](testing.md).
