"""BP1 scenarios, run inside the test Home Assistant container by tests/run.sh.

Frigate-like MQTT messages are published to the test broker; the bp1_test fixture
simulates two Frigate 0.18.4 APIs (127.0.0.1:5000 and :5001) and exposes a control
API (127.0.0.1:5099). Every case checks the reads, the POSTs, the final sub label
in Frigate and the confirmations seen on {prefix}/blueprints/objects/evaluated;
the activity group checks the logbook entries written on the Frigate camera entities.
Every message seen on the test broker is appended to /out/mqtt-trace.txt.
"""

import itertools
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import paho.mqtt.client as mqtt

CONTRACT = json.load(open("/tests/fixtures/contract-26.json", encoding="utf-8"))
SIM = {1: "http://127.0.0.1:5000", 2: "http://127.0.0.1:5001"}
CONTROL = "http://127.0.0.1:5099"
PREFIX = {1: "frigate", 2: "frigate2"}
MARK = CONTRACT["bp1_config"]["mark"]
MARK2 = "faux_positif"  # custom mark of the instance 2 automation
BLUEPRINT = "mtx26/frigate_false_positive_filter.yaml"
STATE_FILE = "/config/outage.json"
TRACE_FILE = "/out/mqtt-trace.txt"
# BP2 waits 8 s at most for a confirmation: BP1 must confirm well before, with room for a slow CI.
MAX_CONFIRM_DELAY = 5.0

failures: list[str] = []
counter = itertools.count(1)


# --- plumbing ---------------------------------------------------------------
def http(method, url, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json", "X-Cache-Bypass": "1"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def call(domain, service, data=None):
    status, body = http("POST", f"{CONTROL}/_ha/call", {"domain": domain, "service": service, "data": data or {}})
    if status != 200:
        raise RuntimeError(f"{domain}.{service}: {body}")
    return body["result"]


def states(prefix):
    return {s["entity_id"]: s for s in http("GET", f"{CONTROL}/_ha/states?prefix={prefix}")[1]}


def log(clear=True):
    return http("GET", f"{CONTROL}/_ha/log" + ("?clear=1" if clear else ""))[1]


def activity(clear=True):
    """Logbook entries fired since the last clear: name, message, entity_id."""
    return http("GET", f"{CONTROL}/_ha/logbook" + ("?clear=1" if clear else ""))[1]


def entry(entity_id, message):
    """The activity entry expected on a Frigate camera entity: its friendly name and the AI sentence."""
    return {"name": states(entity_id)[entity_id]["attributes"].get("friendly_name"), "message": message,
            "entity_id": entity_id}


def sim(inst, path, body=None):
    return http("POST" if body is not None else "GET", SIM[inst] + path, body)[1]


def check(ok, label, detail=""):
    print(("  ok   " if ok else "  FAIL ") + label + ("" if ok else f" -> {detail}"), flush=True)
    if not ok:
        failures.append(f"{label}: {detail}")


def wait_until(predicate, timeout, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    return predicate()


def anonymous(payload):
    """The AI text is replaced by its length; ids and camera names are synthetic."""
    try:
        data = json.loads(payload)
    except ValueError:
        return payload.decode(errors="replace")
    if isinstance(data, dict) and isinstance(data.get("description"), str):
        data["description"] = f"<{len(data['description'])} chars>"
    return json.dumps(data, ensure_ascii=False)


class Broker:
    """Publishes Frigate-like messages, traces the broker and records every BP1 confirmation (simulated BP2 consumer)."""

    def __init__(self, reader=None):
        # reader(inst, event_id) -> sub label in Frigate right now, as a BP2 consumer would re-read it.
        self.reader = reader or (lambda inst, eid: (lambda r: r[1].get("sub_label") if r[0] == 200 else "?")(
            http("GET", f"{SIM[inst]}/_sim/raw/{eid}")))
        self.confirmations: list[dict] = []
        self.trace: list[str] = []
        self.lock = threading.Lock()
        # MQTT 5 with retain-as-published: the retain flag is the publisher's, not the broker's forwarding one.
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"bp1-driver-{time.time()}",
                                  protocol=mqtt.MQTTv5)
        self.client.on_message = self.on_message
        self.client.on_connect = lambda c, u, f, rc, p=None: self.subscribe()
        self.client.connect("mqtt", 1883)
        self.client.loop_start()
        wait_until(lambda: self.client.is_connected(), 10)

    def subscribe(self):
        self.client.subscribe("#", options=mqtt.SubscribeOptions(qos=2, retainAsPublished=True))

    def on_message(self, client, userdata, msg):
        now = time.time()
        with self.lock:
            self.trace.append(f"{time.strftime('%H:%M:%S', time.gmtime(now))}.{int(now % 1 * 1000):03d} "
                              f"qos {msg.qos} retain {int(msg.retain)} {msg.topic} {anonymous(msg.payload)}")
        if not msg.topic.endswith("/blueprints/objects/evaluated"):
            return
        payload = json.loads(msg.payload)
        inst = 2 if msg.topic.startswith("frigate2/") else 1
        seen = self.reader(inst, payload.get("event_id"))
        with self.lock:
            self.confirmations.append({"topic": msg.topic, "payload": payload, "qos": msg.qos,
                                       "retain": msg.retain, "seen": seen, "t": now})

    def publish(self, topic, payload, retain=False):
        self.client.publish(topic, payload if isinstance(payload, str) else json.dumps(payload), qos=1, retain=retain).wait_for_publish(5)

    def of(self, event_id):
        with self.lock:
            return [c for c in self.confirmations if c["payload"].get("event_id") == event_id]

    def close(self):
        self.client.loop_stop()
        self.client.disconnect()
        with open(TRACE_FILE, "a", encoding="utf-8") as out:
            out.writelines(line + "\n" for line in self.trace)


def automations():
    return {k: v for k, v in states("automation.").items() if k.startswith("automation.bp1_")}


def settle(before, expect_run=True):
    """Wait until a BP1 run was triggered (if expected) and none is running or queued."""
    if expect_run:
        triggered = wait_until(lambda: any(
            a["attributes"].get("last_triggered") != before.get(k, {}).get("attributes", {}).get("last_triggered")
            for k, a in automations().items()), 5)
        if not triggered:
            return False
    else:
        time.sleep(1.5)
    return bool(wait_until(lambda: all(not a["attributes"].get("current") for a in automations().values())
                           and time.sleep(0.2) is None
                           and all(not a["attributes"].get("current") for a in automations().values()), 30))


def new_id():
    return f"{1797253000 + next(counter)}.000001-t{next(counter):05d}"


def serialize(answer, variant):
    if variant == "compact":
        return json.dumps(answer, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(answer, ensure_ascii=False, indent=2)  # Frigate strips surrounding whitespace


def evaluate(broker, *, inst=1, camera="garden", label="person", stored, before=None, message=None,
             knobs=None, review=None, send_camera=True, expect_run=True, event_id=None):
    """One description: store the event in Frigate, publish its MQTT message, wait for BP1."""
    event_id = event_id or new_id()
    sim(inst, "/_sim/reset", knobs or {})
    sim(inst, "/_sim/event", {"id": event_id, "camera": camera, "label": label, "sub_label": before,
                              "description": stored})
    if review:
        sim(inst, "/_sim/review", dict(review, detections=review.get("detections", [event_id])))
    msg = {"type": "description", "id": event_id, "description": stored if message is None else message}
    if send_camera:
        msg["camera"] = camera
    before_states = automations()
    activity()
    start = time.time()
    broker.publish(f"{PREFIX[inst]}/tracked_object_update", msg)
    done = settle(before_states, expect_run)
    time.sleep(0.2)  # let the last confirmation reach the driver
    requests = sim(inst, "/_sim/log")
    raw = sim(inst, f"/_sim/raw/{event_id}")
    return {
        "id": event_id, "done": done, "final": raw.get("sub_label") if raw else "?",
        "posts": [r["body"]["subLabel"] for r in requests if r["method"] == "POST"],
        "reads": sum(1 for r in requests if r["path"].startswith("/api/events/") and r["method"] == "GET"),
        "review_reads": sum(1 for r in requests if r["path"].startswith("/api/review/")),
        "confirmations": broker.of(event_id), "camera": camera, "start": start, "activity": activity(),
    }


def expect(r, name, *, final, posts, confirmed=True, mark=MARK, max_delay=MAX_CONFIRM_DELAY):
    """Common checks: final state, POSTs, no review read, and a single confirmation only once the state is visible."""
    problems = []
    if not r["done"]:
        problems.append("run not observed or not finished")
    if r["final"] != final:
        problems.append(f"final sub_label {r['final']!r} != {final!r}")
    if r["posts"] != posts:
        problems.append(f"POSTs {r['posts']} != {posts}")
    if r["review_reads"]:
        problems.append(f"{r['review_reads']} review reads")
    conf = r["confirmations"]
    if confirmed:
        if len(conf) != 1:
            problems.append(f"{len(conf)} confirmations")
        for c in conf:
            want = {"event_id": r["id"], "camera": r["camera"]}
            if c["payload"] != want:
                problems.append(f"payload {c['payload']} != {want}")
            if c["qos"] != 1 or c["retain"]:
                problems.append(f"qos {c['qos']} retain {c['retain']}")
            if c["seen"] != final:
                problems.append(f"confirmed while Frigate showed {c['seen']!r}")
            if max_delay is not None and c["t"] - r["start"] > max_delay:
                problems.append(f"confirmed {c['t'] - r['start']:.2f} s after the description > {max_delay} s")
    elif conf:
        problems.append(f"unexpected confirmation {conf}")
    check(not problems, name, "; ".join(problems))


def answer_of(decision):
    return {"accept": {"description": "x", "person": True}, "reject": {"description": "x", "person": False},
            "keep": {"description": "x"}}[decision]


def outcome(decision, before, mark=MARK):
    """Write table of #34 and the owner's decision on #34: (final sub label, POST bodies).

    A rejection overwrites any other sub label with the mark; acceptance and keep never touch one.
    """
    if decision == "reject" and before != mark:
        return mark, [mark]
    if decision == "accept" and before == mark:
        return None, [""]
    return before, []


# --- setup ------------------------------------------------------------------
def automation(alias, **inputs):
    return {"id": alias, "alias": alias, "use_blueprint": {"path": BLUEPRINT, "input": inputs}}


def write_automations(items):
    with open("/config/automations.yaml", "w", encoding="utf-8") as out:
        json.dump(items, out)  # JSON is valid YAML
    call("automation", "reload")
    wait_until(lambda: len(automations()) == len(items), 20)
    time.sleep(2)  # MQTT subscriptions of the reloaded automations


def setup(broker, cameras=5, publish_availability=True):
    status = wait_until(lambda: (lambda s: s if s and (s.get("ready") or s.get("error")) else None)(
        (lambda: http("GET", f"{CONTROL}/_ha/ready")[1])() if _reachable() else None), 240, 1)
    if not status or status.get("error"):
        raise SystemExit(f"Home Assistant not ready: {status}")
    for inst in (1, 2) if publish_availability else ():  # what Frigate publishes, retained
        broker.publish(f"{PREFIX[inst]}/available", "online", retain=True)
    entries = sorted(http("GET", f"{CONTROL}/_ha/entries")[1], key=lambda e: e["url"])
    cams = wait_until(lambda: (lambda c: c if len(c) >= cameras and all(v["state"] != "unavailable" for v in c.values()) else None)(
        {k: v for k, v in states("camera.").items()}), 60)
    if not cams:
        raise SystemExit(f"Frigate cameras not available: {states('camera.')}")
    names = {k: (v["attributes"].get("camera_name"), v["attributes"].get("client_id")) for k, v in cams.items()}
    print("cameras:", names, flush=True)
    return [e["entry_id"] for e in entries]


def _reachable():
    try:
        urllib.request.urlopen(f"{CONTROL}/_ha/ready", timeout=2)
        return True
    except OSError:
        return False


def standard_automations(e1, e2, extra=(), mark2=MARK2):
    accept, reject = CONTRACT["bp1_config"]["priority_accept_fields"], CONTRACT["bp1_config"]["priority_reject_fields"]
    return [
        automation("bp1_default", frigate_instance=e1, cameras=["camera.front"], debug=True),
        automation("bp1_contract", cameras=["camera.garden"], priority_accept_fields=accept,
                   priority_reject_fields=reject),
        automation("bp1_both", frigate_instance=e1, cameras=["camera.yard"],
                   priority_accept_fields=["delivery"], priority_reject_fields=["delivery"]),
        automation("bp1_instance2", frigate_instance=e2, api_connection="frigate2_api",
                   mqtt_prefix="frigate2", false_positive_label=mark2),
        *extra,
    ]


# --- scenarios ----------------------------------------------------------------
def contract_cases(broker):
    print("# #26 contract: priority_cases, structure_cases, write_cases (compact and spaced)")
    pc = CONTRACT["priority_cases"]
    for variant in ("compact", "spaced"):
        for i, row in enumerate(pc["rows"]):
            for before in (None, MARK):  # also: accept removes an existing mark, reject marks a confirmed object
                final, posts = outcome(row["decision"], before)
                r = evaluate(broker, stored=serialize(row["answer"], variant), before=before)
                expect(r, f"priority[{i}] {variant} before={before} -> {row['decision']}", final=final, posts=posts)
        both = pc["same_key_in_both_lists"]
        final, posts = outcome(both["decision"], None)
        r = evaluate(broker, camera="yard", stored=serialize(both["answer"], variant))
        expect(r, f"same key in both lists {variant} -> accept", final=final, posts=posts)
        for i, row in enumerate(pc["default_config"]["rows"]):
            for before in (None, MARK):
                final, posts = outcome(row["decision"], before)
                r = evaluate(broker, camera="front", stored=serialize(row["answer"], variant), before=before)
                expect(r, f"default config[{i}] {variant} before={before} -> {row['decision']}", final=final, posts=posts)
        for i, row in enumerate(pc["other_label"]["rows"]):
            for before in (None, MARK):
                final, posts = outcome(row["decision"], before)
                r = evaluate(broker, label=pc["other_label"]["label"], stored=serialize(row["answer"], variant), before=before)
                expect(r, f"other label car[{i}] {variant} before={before} -> {row['decision']}", final=final, posts=posts)
        for i, row in enumerate(CONTRACT["write_cases"]["rows"]):
            # The dataset's action says which POST is expected, if any.
            posts = [json.loads(row["action"][len("POST "):])["subLabel"]] if row["action"].startswith("POST ") else []
            assert outcome(row["decision"], row["sub_label_before"]) == (row["after"], posts), row
            log()
            r = evaluate(broker, stored=serialize(answer_of(row["decision"]), variant), before=row["sub_label_before"])
            expect(r, f"write[{i}] {variant} {row['decision']} before={row['sub_label_before']}", final=row["after"], posts=posts)
            warnings = [l["message"] for l in log() if l["level"] == "WARNING" and l["logger"].startswith("blueprints.")]
            check(not warnings, f"write[{i}] {variant}: no warning", warnings)
    for i, raw in enumerate(CONTRACT["structure_cases"]["raw"]):
        for before in (None, MARK):
            r = evaluate(broker, stored=raw, before=before)
            expect(r, f"structure[{i}] before={before} -> keep", final=before, posts=[])


def contract_sequences(broker):
    print("# #26 contract: sequences")
    for variant in ("compact", "spaced"):
        for seq in CONTRACT["sequences"]:
            sid = seq["id"]
            if "stored" in seq and "message" not in seq:
                event_id, finals = new_id(), []
                sim(1, "/_sim/reset", {})
                for step in seq["stored"]:
                    answer = step
                    sim(1, "/_sim/event", {"id": event_id, "camera": "garden", "description": serialize(answer, variant)})
                    before = automations()
                    broker.publish("frigate/tracked_object_update", {"type": "description", "id": event_id,
                                   "description": serialize(answer, variant), "camera": "garden"})
                    settle(before)
                    finals.append(sim(1, f"/_sim/raw/{event_id}")["sub_label"])
                time.sleep(0.2)
                want = {"true_then_false": [None, MARK], "false_then_true": [MARK, None],
                        "false_then_unknown": [MARK, MARK]}[sid]
                n = len(broker.of(event_id))
                check(finals == want and n == seq["bp1_confirmations"], f"sequence {sid} {variant}",
                      f"states {finals} != {want} or {n} confirmations")
            elif sid == "late_old_message":
                stored, late = seq["stored"][0], seq["message"]
                r = evaluate(broker, stored=serialize(stored, variant), message=serialize(late, variant))
                expect(r, f"sequence {sid} {variant}: stored version judged", final=None, posts=[])
            # #26 still expects a review_id here: BP1 no longer reads reviews (see the confirmation contract).
            elif sid == "after_review_end":
                r = evaluate(broker, stored=serialize(answer_of("reject"), variant),
                             review={"id": "review-ended", "camera": "garden", "end_time": 1797253990.0})
                expect(r, f"sequence {sid} {variant}: confirmed, review not read", final=MARK, posts=[MARK])
            elif sid == "review_missing":
                r = evaluate(broker, stored=serialize(answer_of("reject"), variant))
                expect(r, f"sequence {sid} {variant}: confirmed, review not read", final=MARK, posts=[MARK])
            # A shared sequence whose BP1 expectation ("nothing") has no message to replay.
            # The nearest BP1 class, an empty description, is a structure_cases row.
            elif sid == "provider_down":
                check(seq.get("bp1") == "nothing" and "stored" not in seq and "message" not in seq,
                      f"sequence {sid}: still no BP1 step", seq)
                continue
            else:
                check(False, f"sequence {sid}", "not handled by the driver")


def api_and_mqtt(broker):
    print("# #42/#43: delayed visibility, refusals, replacements, reviews, duplicates")
    reject = serialize(answer_of("reject"), "compact")
    accept = serialize(answer_of("accept"), "compact")

    r = evaluate(broker, stored=reject, knobs={"visible_after_reads": 3})
    expect(r, "POST visible after 3 reads: confirmed only then", final=MARK, posts=[MARK])
    check(all(x.get("bypass") for x in sim(1, "/_sim/log") if x["method"] == "GET"),
          "every GET bypasses Frigate's 5 s nginx cache")
    check(r["reads"] == 1 + 4, "POST visible after 3 reads: 1 read + 4 re-reads", r["reads"])

    r = evaluate(broker, stored=reject, knobs={"visible_after_reads": 50})
    expect(r, "POST never visible: no confirmation, no new POST", final=None, posts=[MARK], confirmed=False)
    check(r["reads"] == 1 + 10, "POST never visible: re-reads bounded to 10", r["reads"])
    check(any("not visible" in l["message"] for l in log()), "POST never visible: warning logged")

    r = evaluate(broker, stored=reject, knobs={"post_status": 403})
    expect(r, "POST refused (403): no confirmation, no retry", final=None, posts=[MARK], confirmed=False)
    check(any("refused (HTTP 403)" in l["message"] for l in log()), "POST refused: warning logged")

    r = evaluate(broker, stored=reject, knobs={"get_status": 500})
    expect(r, "GET error (500): no write, no confirmation", final=None, posts=[], confirmed=False)
    check(any("read failed (HTTP 500)" in l["message"] for l in log()), "GET error: warning logged")

    r = evaluate(broker, stored=reject, knobs={"replace_description_after_post": accept})
    expect(r, "description replaced during verification: no confirmation", final=MARK, posts=[MARK], confirmed=False)
    before = automations()  # Frigate then publishes the replacement
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": r["id"], "description": accept, "camera": "garden"})
    settle(before)
    time.sleep(0.2)
    final = sim(1, f"/_sim/raw/{r['id']}")["sub_label"]
    posts = [x["body"]["subLabel"] for x in sim(1, "/_sim/log") if x["method"] == "POST"]
    conf = broker.of(r["id"])
    check(final is None and posts == [MARK, ""] and len(conf) == 1 and conf[0]["seen"] is None,
          "replacement then evaluated: mark removed and confirmed once", f"{final} {posts} {conf}")

    # Frigate names an object's review only in {prefix}/reviews: BP1 never asks its API (404 until then).
    r = evaluate(broker, stored=reject, review={"id": "review-1", "camera": "garden"})
    expect(r, "review holding the object: not read, confirmation without review", final=MARK, posts=[MARK])
    log()
    r = evaluate(broker, stored=reject)
    expect(r, "review not saved yet: not read", final=MARK, posts=[MARK])
    lines = [l["message"] for l in log() if "/api/review/" in l["message"]]
    check(not lines, "review not saved yet: no 404 warning from rest_command", lines)

    event_id = new_id()  # duplicate message
    sim(1, "/_sim/reset", {})
    sim(1, "/_sim/event", {"id": event_id, "camera": "garden", "description": reject})
    before = automations()
    msg = {"type": "description", "id": event_id, "description": reject, "camera": "garden"}
    broker.publish("frigate/tracked_object_update", msg)
    broker.publish("frigate/tracked_object_update", msg)
    settle(before)
    time.sleep(0.2)
    posts = [x["body"]["subLabel"] for x in sim(1, "/_sim/log") if x["method"] == "POST"]
    conf = broker.of(event_id)
    check(posts == [MARK] and len(conf) == 2 and all(c["seen"] == MARK for c in conf),
          "duplicate message: one POST, two confirmations", f"{posts} {conf}")

    event_id = new_id()  # two quick corrections: Frigate saved both before BP1 reads
    sim(1, "/_sim/reset", {})
    sim(1, "/_sim/event", {"id": event_id, "camera": "garden", "description": reject})
    before = automations()
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": event_id, "description": reject, "camera": "garden"})
    sim(1, "/_sim/event", {"id": event_id, "camera": "garden", "description": accept})
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": event_id, "description": accept, "camera": "garden"})
    settle(before)
    time.sleep(0.2)
    final = sim(1, f"/_sim/raw/{event_id}")["sub_label"]
    posts = [x["body"]["subLabel"] for x in sim(1, "/_sim/log") if x["method"] == "POST"]
    conf = broker.of(event_id)
    check(final is None and posts in ([], [MARK, ""]) and len(conf) in (1, 2) and conf[-1]["seen"] is None,
          "two quick corrections: last stored verdict wins, no unverified confirmation", f"{final} {posts} {conf}")

    # Description replaced while the POST is not yet visible: wait for the write before judging the replacement.
    r = evaluate(broker, stored=reject, knobs={"visible_after_reads": 2, "replace_description_after_post": accept})
    expect(r, "replaced before the write is visible: no confirmation", final=MARK, posts=[MARK], confirmed=False)
    before = automations()
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": r["id"], "description": accept, "camera": "garden"})
    settle(before)
    time.sleep(0.2)
    for _ in range(3):  # anything still pending in Frigate shows now
        http("GET", f"{SIM[1]}/api/events/{r['id']}")
    final = sim(1, f"/_sim/raw/{r['id']}")["sub_label"]
    posts = [x["body"]["subLabel"] for x in sim(1, "/_sim/log") if x["method"] == "POST"]
    conf = broker.of(r["id"])
    check(final is None and posts == [MARK, ""] and [c["seen"] for c in conf] == [None],
          "replaced before the write is visible: the next run sees the mark, removes it, confirms",
          f"final={final!r} posts={posts} seen={[c['seen'] for c in conf]}")

    # The write is applied but its answer is lost: verify it rather than give up or POST again.
    r = evaluate(broker, stored=reject, knobs={"status_after_apply": 502, "visible_after_reads": 1})
    expect(r, "POST answered 502 but applied: verified then confirmed", final=MARK, posts=[MARK])
    r = evaluate(broker, stored=reject, knobs={"delay_after_apply": 11})
    # The 10 s timeout of rest_command comes first: this confirmation arrives after BP2's 8 s wait.
    expect(r, "POST timed out but applied: verified then confirmed", final=MARK, posts=[MARK], max_delay=None)
    r = evaluate(broker, stored=reject, knobs={"status_after_apply": 502, "visible_after_reads": 50})
    expect(r, "POST answered 502, never visible: no confirmation, no retry", final=None, posts=[MARK], confirmed=False)


def scope_cases(broker, e1, e2):
    print("# #41: scope, instances, homonymous cameras, renaming")
    reject = serialize(answer_of("reject"), "compact")

    r = evaluate(broker, camera="front", stored=reject, send_camera=False)
    expect(r, "message without camera: camera read from the event (bp1_default)", final=MARK, posts=[MARK])
    # 3 automations on instance 1 read once each, then the owner re-reads its write once.
    check(r["reads"] == 3 + 1, "message without camera: each automation reads once, only the owner writes", r["reads"])

    r = evaluate(broker, camera="porch", stored=reject, expect_run=True)
    check(r["done"] and r["reads"] == 0 and r["posts"] == [] and not r["confirmations"],
          "camera outside every scope: triggered, not read", f"{r['done']} {r['reads']} {r['posts']}")

    r = evaluate(broker, inst=2, camera="front", stored=reject)
    expect(r, "instance 2, homonymous camera front: written on instance 2 only, custom mark",
           final=MARK2, posts=[MARK2])
    check(not [x for x in sim(1, "/_sim/log") if x["method"] == "POST"], "instance 1 untouched")

    event_id = new_id()  # the id exists only on instance 2, the message arrives under instance 1's prefix
    sim(1, "/_sim/reset", {})
    sim(2, "/_sim/reset", {})
    sim(2, "/_sim/event", {"id": event_id, "camera": "front", "description": reject})
    before = automations()
    activity()
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": event_id, "description": reject, "camera": "front"})
    settle(before)
    check(not [x for x in sim(1, "/_sim/log") + sim(2, "/_sim/log") if x["method"] == "POST"]
          and sim(2, f"/_sim/raw/{event_id}")["sub_label"] is None and not broker.of(event_id),
          "message under the wrong prefix: 404 on its instance, no write in Frigate")
    check(any("HTTP 404" in l["message"] for l in log()), "wrong prefix: warning logged")
    got = activity()
    check(got == [], "wrong prefix: no activity entry", got)

    event_id = new_id()  # same id on both instances
    for inst in (1, 2):
        sim(inst, "/_sim/reset", {})
        sim(inst, "/_sim/event", {"id": event_id, "camera": "front", "description": reject})
    r = evaluate(broker, inst=2, camera="front", stored=reject, event_id=event_id)
    check(sim(1, f"/_sim/raw/{event_id}") is None or sim(1, f"/_sim/raw/{event_id}")["sub_label"] is None,
          "same id on both instances: instance 1 untouched")

    # Mixed selection, and no instance at all: suspended, nothing read nor written.
    log()
    write_automations(standard_automations(e1, e2, extra=[
        automation("bp1_mixed", cameras=["camera.front", "camera.garden_2"], api_connection="frigate2_api",
                   mqtt_prefix="frigate2"),
        automation("bp1_noinstance", mqtt_prefix="frigate2", api_connection="frigate2_api")]))
    call("automation", "turn_off", {"entity_id": "automation.bp1_instance2"})
    r = evaluate(broker, inst=2, camera="garden", stored=reject)
    check(r["done"] and r["reads"] == 0 and r["posts"] == [] and not r["confirmations"],
          "mixed selection / no instance: triggered, no read, no write", f"{r['done']} {r['reads']} {r['posts']}")
    lines = [l["message"] for l in log()]
    check(any("several Frigate instances" in m for m in lines) and any("Frigate instance missing" in m for m in lines),
          "mixed selection / no instance: configuration warnings", lines[-4:])
    write_automations(standard_automations(e1, e2))
    call("automation", "turn_on", {"entity_id": "automation.bp1_instance2"})  # a reload keeps it off
    time.sleep(2)

    # Instance 2 unavailable: its cameras lose camera_name, nothing is processed.
    broker.publish("frigate2/available", "offline", retain=True)
    wait_until(lambda: states("camera.front_2")["camera.front_2"]["state"] == "unavailable", 10)
    r = evaluate(broker, inst=2, camera="front", stored=reject)
    check(r["done"] and r["reads"] == 0 and r["posts"] == [] and not r["confirmations"],
          "unavailable instance: triggered but not processed", f"{r['done']} {r['reads']} {r['posts']}")
    broker.publish("frigate2/available", "online", retain=True)
    wait_until(lambda: states("camera.front_2")["camera.front_2"]["state"] != "unavailable", 10)
    r = evaluate(broker, inst=2, camera="front", stored=reject)
    expect(r, "instance available again: processed", final=MARK2, posts=[MARK2])

    # Renaming in Home Assistant.
    http("POST", f"{CONTROL}/_ha/entity", {"entity_id": "camera.front", "name": "Entrée"})
    r = evaluate(broker, camera="front", stored=reject)
    expect(r, "camera renamed (display name): still processed", final=MARK, posts=[MARK])
    http("POST", f"{CONTROL}/_ha/entity", {"entity_id": "camera.garden_2", "new_entity_id": "camera.jardin_2"})
    r = evaluate(broker, inst=2, camera="garden", stored=reject)
    expect(r, "entity id changed, empty selection: still processed", final=MARK2, posts=[MARK2])
    http("POST", f"{CONTROL}/_ha/entity", {"entity_id": "camera.front", "new_entity_id": "camera.entree"})
    log()
    r = evaluate(broker, camera="front", stored=reject)
    check(r["posts"] == [] and not r["confirmations"], "selected entity id changed: selection lost, not widened",
          f"{r['posts']}")
    check(any("not found or unavailable: camera.front" in l["message"] for l in log()),
          "selection lost: warning names the lost camera")
    http("POST", f"{CONTROL}/_ha/entity", {"entity_id": "camera.entree", "new_entity_id": "camera.front"})
    http("POST", f"{CONTROL}/_ha/entity", {"entity_id": "camera.jardin_2", "new_entity_id": "camera.garden_2"})

    # Camera added to Frigate after the automation: covered by the empty selection.
    sim(2, "/_sim/camera", {"name": "porch"})
    call("homeassistant", "reload_config_entry", {"entry_id": e2})
    wait_until(lambda: (states("camera.porch").get("camera.porch") or {}).get("state") not in (None, "unavailable"), 30)
    r = evaluate(broker, inst=2, camera="porch", stored=reject)
    expect(r, "camera added later, empty selection: processed", final=MARK2, posts=[MARK2])

    # Values that look like literals must stay strings: a numeric camera name, marks "True" and "None".
    sim(2, "/_sim/camera", {"name": "123"})
    call("homeassistant", "reload_config_entry", {"entry_id": e2})
    wait_until(lambda: any(v["attributes"].get("camera_name") == "123" for v in states("camera.").values()), 30)
    r = evaluate(broker, inst=2, camera="123", stored=reject)
    expect(r, "numeric camera name: processed, camera published as a string", final=MARK2, posts=[MARK2])
    # Home Assistant strips rendered action data: a mark with outer spaces could never be verified.
    log()
    write_automations(standard_automations(e1, e2, mark2="fp "))
    r = evaluate(broker, inst=2, camera="front", stored=reject)
    check(r["done"] and r["reads"] == 0 and r["posts"] == [] and not r["confirmations"]
          and any("invalid sub label" in l["message"] for l in log()),
          "mark with outer spaces: refused, nothing read nor written", f"{r['reads']} {r['posts']}")
    for mark in ("True", "None"):
        write_automations(standard_automations(e1, e2, mark2=mark))
        r = evaluate(broker, inst=2, camera="front", stored=reject)
        expect(r, f"mark {mark!r}: written and verified as text", final=mark, posts=[mark])
        r = evaluate(broker, inst=2, camera="front", stored=serialize(answer_of("accept"), "compact"), before=mark)
        expect(r, f"mark {mark!r}: removed on acceptance", final=None, posts=[""])
    write_automations(standard_automations(e1, e2))

    # A camera name from MQTT is never written to the log unless it is a valid Frigate name.
    log()
    r = evaluate(broker, camera="x\n<b>" + "y" * 200, stored=reject, expect_run=True)
    lines = [l["message"] for l in log() if l["logger"].startswith("blueprints.")]
    check(r["reads"] == 0 and lines and not any("<b>" in m or "yyyy" in m for m in lines),
          "invalid camera name from MQTT: not processed, not logged verbatim", lines)


def consumer_and_logs(broker):
    print("# #43: no consumer, retain false, debug log content")
    reject = serialize({"description": "Ombre secrète", "person": False}, "compact")
    broker.trace.append("--- trace paused: no subscriber while BP1 publishes (consumer group)")
    broker.client.unsubscribe("#")
    time.sleep(0.3)
    log()
    r = evaluate(broker, camera="front", stored=reject)
    check(r["final"] == MARK and r["posts"] == [MARK] and r["done"], "no consumer (BP2 absent): mark set anyway")
    late = []
    probe = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="bp1-late")
    probe.on_message = lambda c, u, m: late.append(m.topic)
    probe.connect("mqtt", 1883)
    probe.subscribe("+/blueprints/objects/evaluated", qos=1)
    probe.loop_start()
    time.sleep(1.5)
    probe.loop_stop()
    probe.disconnect()
    check(late != [], "confirmation not retained", late)
    lines = log()
    check(not [l for l in lines if l["level"] in ("ERROR", "CRITICAL")], "no error logged", lines)
    debug = [l["message"] for l in lines if l["logger"].startswith("blueprints.")]
    check(any("decision reject" in m for m in debug) and not any("Ombre" in m for m in debug),
          "debug log: decision without the AI description", debug)
    broker.subscribe()
    time.sleep(0.3)


def reload_cases(broker, e1, e2):
    print("# no catch-up: stopping the automation (restart, edit, turn off) empties the queue")
    reject = serialize(answer_of("reject"), "compact")
    ids = [new_id() for _ in range(3)]
    sim(1, "/_sim/reset", {"visible_after_reads": 6})
    for event_id in ids:
        sim(1, "/_sim/event", {"id": event_id, "camera": "garden", "description": reject})
    for event_id in ids:  # the first one is being verified, the two others wait in the queue
        broker.publish("frigate/tracked_object_update", {"type": "description", "id": event_id, "description": reject, "camera": "garden"})
    wait_until(lambda: any(x["method"] == "POST" for x in sim(1, "/_sim/log")), 10)
    # turn_off stops the runs as a restart does; an unchanged automation is not touched by a reload.
    call("automation", "turn_off", {"entity_id": "automation.bp1_contract"})
    call("automation", "turn_on", {"entity_id": "automation.bp1_contract"})
    time.sleep(4)
    read_ids = {x["path"].split("/")[3] for x in sim(1, "/_sim/log") if x["path"].startswith("/api/events/")}
    check(not any(broker.of(i) for i in ids) and read_ids == {ids[0]},
          "stopped: the running and queued evaluations are dropped, never replayed", f"read {read_ids}")
    r = evaluate(broker, stored=reject)
    expect(r, "stopped: the next description is processed", final=MARK, posts=[MARK])


def logbook_rest(entity_id, since, token):
    """The entity's activity as Home Assistant's REST API lists it (logbook filtered on the entity)."""
    start = urllib.parse.quote(time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(since)))
    req = urllib.request.Request(f"http://127.0.0.1:8123/api/logbook/{start}?entity={entity_id}",
                                 headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def activity_cases(broker, e1, e2):
    print("# camera activity: one logbook entry per AI answer, on the Frigate camera entity")

    def garden(text):
        return [entry("camera.garden", text)]

    def row(name, r, want, **marking):
        if marking:
            expect(r, f"{name}: marking unchanged", **marking)
        check(r["done"] and r["activity"] == want, f"{name}: {want[0]['message'] if want else 'no entry'}",
              r["activity"])

    # Same reading as BP2 (#26 set): BP2's text, or no entry where BP2 keeps its classic alert text.
    for n, raw in enumerate(CONTRACT["structure_cases"]["raw"]):
        text = CONTRACT["structure_cases"]["bp2_text"][n]
        row(f"structure[{n}]", evaluate(broker, stored=raw), [] if text == "classic alert text" else garden(text),
            final=None, posts=[])
    for variant in ("compact", "spaced"):
        for n, case in enumerate(CONTRACT["bp2_cases"]["rows"]):
            raw = case.get("raw") or serialize(case["answer"], variant)
            row(f"bp2_cases[{n}] {variant}", evaluate(broker, stored=raw),
                garden(case.get("raw") or case["answer"]["description"]))

    # Decision table: sentence x option x camera x Frigate API.
    described = serialize({"description": "  Un livreur dépose un colis.  ", "person": True}, "compact")
    plain = "  Un chat traverse le jardin.  "
    undescribed = serialize({"person": False}, "compact")
    blank = serialize({"description": "   ", "person": False}, "compact")
    r = evaluate(broker, stored=described)
    row("JSON with a description, read ok", r, garden("Un livreur dépose un colis."), final=None, posts=[])
    token = http("POST", f"{CONTROL}/_ha/token", {})[1]["token"]
    lines = wait_until(lambda: [e for e in logbook_rest("camera.garden", r["start"] - 1, token)
                                if e.get("message") == "Un livreur dépose un colis."], 15)
    check([(e.get("entity_id"), e.get("name")) for e in lines or []] == [("camera.garden", garden("")[0]["name"])],
          "listed once in camera.garden's activity (REST /api/logbook)", lines)
    row("plain text, read ok", evaluate(broker, stored=plain), garden("Un chat traverse le jardin."),
        final=None, posts=[])
    row("JSON without a description", evaluate(broker, stored=undescribed), [], final=None, posts=[])
    row("empty description", evaluate(broker, stored=""), [], final=None, posts=[])
    row("JSON with a blank description", evaluate(broker, stored=blank), [], final=MARK, posts=[MARK])
    # The entry needs Frigate's confirmation: no read, no entry, and the marking is unchanged.
    for name, stored in (("JSON with a description", described), ("plain text", plain),
                         ("JSON without a description", undescribed)):
        row(f"{name}, read error (500)", evaluate(broker, stored=stored, knobs={"get_status": 500}), [],
            final=None, posts=[], confirmed=False)
    # The text is the description Frigate stored: a forged MQTT description is never written.
    row("MQTT description differs from the stored one",
        evaluate(broker, stored=described, message="Texte qui ne vient pas de Frigate."),
        garden("Un livreur dépose un colis."), final=None, posts=[])
    long_text = "Une personne marche. " * 80
    row("description over 1000 characters", evaluate(broker, stored=serialize({"description": long_text}, "compact")),
        garden(long_text.strip()[:1000]), final=None, posts=[])
    # Sentences that read as literals stay text; a template is never rendered.
    for text in ("None", "123", "True", "{{ 1 + 1 }} {% if %}"):
        row(f"description {text!r}", evaluate(broker, stored=serialize({"description": text}, "compact")),
            garden(text), final=None, posts=[])
    row("camera outside every scope", evaluate(broker, camera="porch", stored=described), [])
    # Without a camera in the message, the camera Frigate confirmed gets the entry.
    row("message without a camera", evaluate(broker, camera="front", stored=described, send_camera=False),
        [entry("camera.front", "Un livreur dépose un colis.")], final=None, posts=[])
    row("invalid id", evaluate(broker, stored=described, event_id="-bad-id"), [])
    check(not sim(1, "/_sim/log"), "invalid id: not read")
    r = evaluate(broker, inst=2, camera="front", stored=described)
    row("instance 2, homonymous camera front", r, [entry("camera.front_2", "Un livreur dépose un colis.")],
        final=None, posts=[], mark=MARK2)
    # The entry carries the friendly name at that time (device name + entity name with has_entity_name).
    old_name = entry("camera.garden", "")["name"]
    http("POST", f"{CONTROL}/_ha/entity", {"entity_id": "camera.garden", "name": "Jardin du test"})
    r = evaluate(broker, stored=described)
    row("display name changed: the entry takes it", r, garden("Un livreur dépose un colis."), final=None, posts=[])
    check(r["activity"] and r["activity"][0]["name"] != old_name, "display name changed: not the old name",
          f"{old_name!r} -> {r['activity']}")
    http("POST", f"{CONTROL}/_ha/entity", {"entity_id": "camera.garden", "name": None})

    # Option turned off: no entry, marking unchanged, read ok or not.
    items = standard_automations(e1, e2)
    next(a for a in items if a["id"] == "bp1_contract")["use_blueprint"]["input"]["camera_activity"] = False
    write_automations(items)
    reject = serialize({"description": "Une ombre bouge.", "person": False}, "compact")
    row("option off, read ok", evaluate(broker, stored=reject), [], final=MARK, posts=[MARK])
    row("option off, read error (500)", evaluate(broker, stored=reject, knobs={"get_status": 500}), [],
        final=None, posts=[], confirmed=False)

    # Configuration refused (mixed selection, no instance): no entry.
    write_automations(standard_automations(e1, e2, extra=[
        automation("bp1_mixed", cameras=["camera.front", "camera.garden_2"], api_connection="frigate2_api",
                   mqtt_prefix="frigate2"),
        automation("bp1_noinstance", mqtt_prefix="frigate2", api_connection="frigate2_api")]))
    call("automation", "turn_off", {"entity_id": "automation.bp1_instance2"})
    r = evaluate(broker, inst=2, camera="garden", stored=described)
    row("configuration refused", r, [])
    check(r["reads"] == 0, "configuration refused: not read", r["reads"])
    write_automations(standard_automations(e1, e2))
    call("automation", "turn_on", {"entity_id": "automation.bp1_instance2"})  # a reload keeps it off
    time.sleep(2)


def main(only=""):
    broker = Broker()
    e1, e2 = setup(broker)
    write_automations(standard_automations(e1, e2))
    log()
    groups = {"contract": lambda: (contract_cases(broker), contract_sequences(broker)),
              "api": lambda: api_and_mqtt(broker), "scope": lambda: scope_cases(broker, e1, e2),
              "consumer": lambda: consumer_and_logs(broker), "reload": lambda: reload_cases(broker, e1, e2),
              "activity": lambda: activity_cases(broker, e1, e2)}
    but = only.startswith("not:")
    names = set(filter(None, only.removeprefix("not:").split(",")))
    if unknown := names - {*groups, "outage"}:  # outage: played by run.sh
        raise SystemExit(f"unknown group: {', '.join(sorted(unknown))}")
    for name, run in groups.items():
        if not names or (name in names) != but:
            run()
    broker.close()


def outage_start():
    broker = Broker()
    event_id = new_id() + "o"
    sim(1, "/_sim/reset", {"visible_after_reads": 6})
    sim(1, "/_sim/event", {"id": event_id, "camera": "garden", "description": serialize(answer_of("reject"), "compact")})
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": event_id,
                   "description": serialize(answer_of("reject"), "compact"), "camera": "garden"})
    posted = wait_until(lambda: any(x["method"] == "POST" for x in sim(1, "/_sim/log")), 10)
    check(bool(posted), "outage: POST sent before the broker stops")
    json.dump({"id": event_id}, open(STATE_FILE, "w"))
    broker.close()


def outage_check():
    event_id = json.load(open(STATE_FILE))["id"]
    broker = Broker()
    settle({}, expect_run=False)
    posts = [x["body"]["subLabel"] for x in sim(1, "/_sim/log") if x["method"] == "POST"]
    check(posts == [MARK] and sim(1, f"/_sim/raw/{event_id}")["sub_label"] == MARK,
          "outage: one POST, mark kept, no blind retry", posts)
    # Home Assistant reconnects and resubscribes: the next description is handled and confirmed.
    ok = wait_until(lambda: states("automation.bp1_contract") and _try_after_outage(broker), 60, 2)
    check(bool(ok), "outage: next description processed and confirmed after the broker is back")
    broker.close()


def _try_after_outage(broker):
    r = evaluate(broker, stored=serialize(answer_of("accept"), "compact"), before=MARK)
    return r["final"] is None and len(r["confirmations"]) == 1


def real():
    """Same blueprint against a disposable Frigate 0.18.4: real event model, POST and asynchronous write."""
    api = "http://frigate:5000"

    def frigate_sub_label(_inst, event_id):
        status, event = http("GET", f"{api}/api/events/{event_id}")
        return event.get("sub_label") if status == 200 else "?"

    broker = Broker(reader=frigate_sub_label)
    (e1,) = setup(broker, cameras=2, publish_availability=False)
    write_automations([automation("bp1_real", frigate_instance=e1, debug=True)])
    print("# real Frigate 0.18.4")
    status, created = http("POST", f"{api}/api/events/front/person/create", {"duration": 1, "include_recording": False})
    event_id = created.get("event_id")
    check(status == 200 and bool(event_id), "manual event created", created)
    wait_until(lambda: http("GET", f"{api}/api/events/{event_id}")[0] == 200, 15)

    def describe(answer, expect_final, name, confirmed=True):
        text = answer if isinstance(answer, str) else serialize(answer, "spaced")
        http("POST", f"{api}/api/events/{event_id}/description", {"description": text})
        before, count, start = automations(), len(broker.of(event_id)), time.time()
        activity()
        # Frigate saves the description, then publishes this message (it does not for the API route used above).
        broker.publish("frigate/tracked_object_update", {"type": "description", "id": event_id, "description": text, "camera": "front"})
        settle(before)
        time.sleep(0.3)
        new = broker.of(event_id)[count:]
        final = frigate_sub_label(1, event_id)
        ok = final == expect_final and len(new) == (1 if confirmed else 0) and all(
            c["seen"] == expect_final and c["payload"] == {"event_id": event_id, "camera": "front"}
            and c["qos"] == 1 and not c["retain"] and c["t"] - start <= MAX_CONFIRM_DELAY for c in new)
        delay = f" ({new[0]['t'] - start:.2f} s to confirmation)" if new else ""
        check(ok, name + delay, f"final {final!r}, confirmations {new}")
        sentence = answer if isinstance(answer, str) else answer["description"]
        entries = activity()
        check(entries == [entry("camera.front", sentence)], f"{name}: one activity entry on camera.front", entries)

    describe({"description": "Ombre", "person": False}, MARK, "reject: marked, verified, confirmed")
    describe({"description": "Ombre", "person": False}, MARK, "same verdict again: confirmed, already marked")
    describe({"description": "Incertain", "person": "true"}, MARK, "string \"true\": mark kept")
    describe("Une personne passe.", MARK, "plain text: mark kept")
    describe({"description": "Passage", "person": True}, None, "accept: mark removed, verified, confirmed")
    http("POST", f"{api}/api/events/{event_id}/sub_label", {"subLabel": "Alice"})
    wait_until(lambda: frigate_sub_label(1, event_id) == "Alice", 10)
    describe({"description": "Passage", "person": True}, "Alice", "accept with a foreign sub label: left untouched")
    describe({"description": "Ombre", "person": False}, MARK, "reject with a foreign sub label: overwritten by the mark")
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": "1797253000.000000-nope00",
                   "description": "{}", "camera": "front"})
    time.sleep(2)
    check(not broker.of("1797253000.000000-nope00") and any("HTTP 404" in l["message"] for l in log()),
          "unknown event: real 404, nothing written nor confirmed")
    activity()
    broker.publish("frigate/tracked_object_update", {"type": "description", "id": "1797253000.000000-nope01",
                   "description": serialize({"description": "Ombre", "person": False}, "compact"), "camera": "front"})
    time.sleep(2)
    entries = activity(clear=False)
    check(entries == [] and not broker.of("1797253000.000000-nope01"),
          "unknown event (404): no activity entry, nothing confirmed", entries)
    broker.close()


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "main"
    {"main": lambda: main(sys.argv[2] if len(sys.argv) > 2 else ""),
     "outage-start": outage_start, "outage-check": outage_check, "real": real}[command]()
    print(f"{len(failures)} failure(s)" if failures else "all checks passed", flush=True)
    sys.exit(1 if failures else 0)
