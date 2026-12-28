"""Replays the BP2 scenarios against a real Home Assistant (tests/run_bp2.sh).

Runs in the mock container of the internal test network. Serves a simulated
Frigate API (two instances, /a and /b) and the push endpoint of the fake
Companion phones, publishes synthetic Frigate MQTT messages with their
times, and checks what the phones receive. Writes the scenario table, the
anonymous log (API calls, correlation key = review id) and the payloads to
the output directory.
"""
import asyncio
import json
import os
import sys
import threading
import time

from aiohttp import web
import paho.mqtt.client as mqtt_client

OUT = sys.argv[1] if len(sys.argv) > 1 else "/out"
PREFIX = {"a": "frigate", "b": "frigate_b"}
# fail: number of next reads answered 500, as when Frigate restarts.
FRIGATE = {i: {"reviews": {}, "events": {}, "viewed": set(), "down": False, "fail": 0} for i in ("a", "b")}
PUSHES: list[dict] = []
CALLS: list[dict] = []
ROWS: list[dict] = []
FAILED: list[str] = []
STATE: dict = {"store": None, "info": None, "acks": set(), "ready": False}
MARK: dict = {}  # times a scenario leaves to the next one
LOOP: asyncio.AbstractEventLoop


# ---------------------------------------------------------------- mock servers
CACHE: dict = {}  # nginx of Frigate 0.18.4: JSON GET answers kept 5 s unless X-Cache-Bypass


async def api(request):
    inst, path = request.match_info["inst"], request.match_info["path"]
    key = (inst, path, request.query_string)
    bypass = request.headers.get("X-Cache-Bypass") == "1"
    if not bypass and key in CACHE and time.time() - CACHE[key][0] < 5:
        CALLS.append({"t": time.time(), "instance": inst, "path": path, "status": CACHE[key][1], "cached": True})
        return web.json_response(CACHE[key][2], status=CACHE[key][1])
    db = FRIGATE[inst]
    status, body = 404, {"success": False, "message": "Review item not found"}
    if db["down"] or db["fail"] > 0:
        db["fail"] = max(0, db["fail"] - 1)
        status, body = 500, {"success": False, "message": "down"}
    elif path.startswith("review/"):
        if (r := db["reviews"].get(path.removeprefix("review/"))) is not None:
            status, body = 200, r
    elif path == "review":
        # As measured on Frigate 0.18.4: over after `after` or going on, reviewed=0 keeps the
        # unreviewed ones, newest first, cut at `limit`.
        q = request.query
        found = [dict(r, has_been_reviewed=r["id"] in db["viewed"]) for r in db["reviews"].values()
                 if r["end_time"] is None or r["end_time"] > float(q.get("after", 0))]
        if q.get("reviewed") == "0":
            found = [r for r in found if not r["has_been_reviewed"]]
        found.sort(key=lambda r: r["start_time"], reverse=True)
        status, body = 200, found[:int(q.get("limit", len(found)))]
    elif path == "event_ids":
        ids = request.query.get("ids", "").split(",")
        status, body = 200, [e for i, e in db["events"].items() if i in ids]
    CALLS.append({"t": time.time(), "instance": inst, "path": path + (
        "?" + request.query_string if request.query_string else ""), "status": status, "bypass": bypass})
    CACHE[key] = (time.time(), status, json.loads(json.dumps(body)))
    return web.json_response(body, status=status)


async def api_post(request):
    """The only write: POST /api/reviews/viewed, as Frigate 0.18.4 accepts it."""
    inst, path = request.match_info["inst"], request.match_info["path"]
    body = await request.json()
    ok = path == "reviews/viewed" and not FRIGATE[inst]["down"] and body.get("reviewed") is True
    if ok:
        FRIGATE[inst]["viewed"].update(body.get("ids") or [])
    CALLS.append({"t": time.time(), "instance": inst, "path": path, "method": "POST", "ids": body.get("ids"),
                  "status": 200 if ok else 500})
    return web.json_response({"success": ok}, status=200 if ok else 500)


async def push(request):
    body = await request.json()
    token = body.get("push_token", "")
    PUSHES.append({"t": time.time(), "phone": token.removeprefix("token-"), "title": body.get("title"),
                   "message": body.get("message"), "data": body.get("data") or {}})
    if token == "token-Broken":
        return web.json_response({"errorMessage": "simulated failure"}, status=500)
    return web.json_response({"rateLimits": {"successful": 1, "errors": 0, "maximum": 500,
                                             "resetsAt": "2026-12-15T00:00:00Z"}}, status=201)


# ---------------------------------------------------------------------- MQTT
client = mqtt_client.Client(mqtt_client.CallbackAPIVersion.VERSION2, client_id="bp2-runner")


def on_message(_c, _u, msg):
    payload = msg.payload.decode()
    if msg.topic == "bp2test/store":
        STATE["store"] = json.loads(payload) if payload else None
    elif msg.topic == "bp2test/info":
        STATE["info"] = json.loads(payload)
    elif msg.topic == "bp2test/ready":
        STATE["ready"] = payload == "on"
    elif msg.topic == "bp2test/ack":
        STATE["acks"].add(json.loads(payload).get("id"))


SENT: list[dict] = []  # MQTT messages published by the scenarios, for the journal


def pub(topic, obj, qos=1):
    if not topic.startswith("bp2test/"):
        SENT.append({"t": time.time(), "topic": topic, "payload": obj})
    client.publish(topic, obj if isinstance(obj, str) else json.dumps(obj), qos=qos)


def journal():
    """One line per message, API call and phone push, in time order; key = review or object id."""
    lines = []
    for m in SENT:
        p = m["payload"]
        key = (p.get("after") or {}).get("id") or p.get("event_id") or p.get("id")
        what = p.get("type") or "evaluated"
        lines.append((m["t"], f"MQTT  {m['topic']:<45} {what:<12} {key}"))
    for c in CALLS:
        lines.append((c["t"], f"API   {c['instance']} {c['path'][:60]:<60} {c['status']}"
                              f"{' cache' if c.get('cached') else ''}"))
    for q in PUSHES:
        lines.append((q["t"], f"PUSH  {q['phone']:<8} {kind(q):<9} {q['data'].get('tag', '')}"))
    lines.sort()
    start = lines[0][0] if lines else 0
    return "\n".join(f"{t - start:9.2f} s  {text}" for t, text in lines) + "\n"


_cmd_id = 0


async def cmd(**kw):
    global _cmd_id
    _cmd_id += 1
    pub("bp2test/cmd", {**kw, "id": _cmd_id})
    await until(lambda: _cmd_id in STATE["acks"], 20, f"command {kw}")


async def until(cond, timeout, what):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.1)
    raise TimeoutError(what)


# ----------------------------------------------------------- Frigate messages
def now():
    return time.time()


def review(inst, rid, cam, objects, kind="new", severity="alert", end=None, publish=True):
    """objects: [(event_id, label)]; the review and its events exist in the API."""
    db = FRIGATE[inst]
    old = db["reviews"].get(rid)
    dets = list(dict.fromkeys((old["data"]["detections"] if old else []) + [e for e, _ in objects]))
    labels = list(dict.fromkeys((old["data"]["objects"] if old else []) + [l for _, l in objects]))
    after = {"id": rid, "camera": cam, "start_time": old["start_time"] if old else now() - 1,
             "end_time": end, "severity": severity, "thumb_path": f"/media/frigate/clips/review/thumb-{cam}-{rid}.webp",
             "data": {"detections": dets, "objects": labels, "verified_objects": [], "sub_labels": [], "zones": [],
                      "audio": [], "thumb_time": now(), "metadata": None}}
    db["reviews"][rid] = after
    for eid, label in objects:
        db["events"].setdefault(eid, {"id": eid, "label": label, "sub_label": None, "camera": cam,
                                      "start_time": now() - 1, "end_time": None, "data": {"description": ""}})
    if publish:
        pub(f"{PREFIX[inst]}/reviews", {"type": kind, "before": old or after, "after": after})


def describe(inst, eid, raw, publish=True, spaced=False):
    if isinstance(raw, dict):
        raw = json.dumps(raw, indent=2, ensure_ascii=False) if spaced else json.dumps(raw, ensure_ascii=False)
    e = FRIGATE[inst]["events"][eid]
    e["data"]["description"] = raw.strip()  # Frigate strips the provider's answer
    if publish:
        pub(f"{PREFIX[inst]}/tracked_object_update",
            {"type": "description", "id": eid, "description": e["data"]["description"], "camera": e["camera"]})


def mark(inst, eid, value):
    FRIGATE[inst]["events"][eid]["sub_label"] = value


def confirm(inst, eid):
    pub(f"{PREFIX[inst]}/blueprints/objects/evaluated", {"event_id": eid, "camera": FRIGATE[inst]["events"][eid]["camera"]})


# ----------------------------------------------------------------- checking
def pushes(rid, since=0.0):
    return [p for p in PUSHES if (p["data"].get("tag") or "").endswith("-" + rid) and p["t"] >= since]


def kind(p):
    if p["message"] == "clear_notification":
        return "withdraw"
    push = p["data"].get("push") or {}
    if push.get("interruption-level") == "passive":
        return "update"
    return "critical" if push.get("interruption-level") == "critical" else "ring"


def loud(rid, since):
    """Sends and withdrawals, without the quiet updates."""
    return [kind(p) for p in pushes(rid, since) if kind(p) != "update"]


def why(rid, key="std"):
    store = STATE["store"] or {}
    for auto, value in store.items():
        if auto.endswith(key) or auto == key:
            r = value["reviews"].get(rid)
            return r.get("why") if r else None
    return None


class Scenario:
    def __init__(self, sid, title, criteria):
        self.sid, self.title, self.criteria, self.t0 = sid, title, criteria, now()
        self.ok = True

    def t(self, at=None):
        return round((at or now()) - self.t0, 1)

    async def at(self, seconds):
        await asyncio.sleep(max(0, self.t0 + seconds - now()))

    def check(self, cond, label):
        if not cond:
            self.ok = False
            FAILED.append(f"{self.sid}: {label}")
            print(f"   FAIL {label}", flush=True)
        else:
            print(f"   ok   {label}", flush=True)

    def record(self, rid, auto="std", note=""):
        got = pushes(rid, self.t0)
        summary = "; ".join(f"{self.t(p['t'])} s {p['phone']} {kind(p)}" for p in got) or "nothing sent"
        ROWS.append({"id": self.sid, "title": self.title, "criteria": self.criteria, "pushes": summary,
                     "why": why(rid, auto), "note": note, "ok": self.ok})
        print(f"   -> {summary} | rules: {why(rid, auto)}", flush=True)
        return got


# ---------------------------------------------------------- configuration
def rule(name, devices, **kw):
    return {"name": name, "devices": devices, **kw}


def other_day():
    """A weekday three days away in Home Assistant's time zone: never in the hours during a run."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    day = datetime.now(ZoneInfo("Europe/Paris")) + timedelta(days=3)
    return ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][day.weekday()]


def automations(info, edit=False):
    ph, fr = info["phones"], info["frigate"]
    a = lambda cam: f"camera.frigate_a_{cam}"
    std_rules = [
        rule("Main", [ph["Pixel"], ph["iPhone"], ph["Broken"], "0000deleteddevice0000000000000"],
             cameras=[a("cam_a"), a("cam_b")], objects=["person", "car"], cooldown=0, critical="priority",
             severities=["alert"], priority_fields=["delivery"]),
        rule("Delay", [ph["Tablet"]], cameras=[a("cam_c"), a("cam_d")], objects=["person"], cooldown=10,
             wait_for_ai=False),
    ]
    if edit:  # Only the second rule changes; the first one must behave the same.
        std_rules[1] = rule("Delay", [ph["Tablet"], ph["Pixel"]], cameras=[a("cam_c"), a("cam_d")],
                            objects=["person"], cooldown=10, wait_for_ai=False)
    return [
        # Stands for the object filter automation: only its on/off state is read.
        {"id": "bp1_stub", "alias": "BP1 stub", "triggers": [{"trigger": "event", "event_type": "bp2_never"}],
         "actions": []},
        {"id": "std", "alias": "BP2 standalone",
         "use_blueprint": {"path": "mtx26/frigate_smart_notifications.yaml",
                           "input": {"frigate_instance": fr["frigate_a"], "rules": std_rules}}},
        {"id": "excl", "alias": "BP2 with false positive exclusion",
         "use_blueprint": {"path": "mtx26/frigate_smart_notifications.yaml",
                           "input": {"frigate_instance": fr["frigate_b"], "exclude_false_positives": True,
                                     "bp1_automation": "automation.bp1_stub",
                                     "review_url": "/lovelace/cameras?advanced-camera-card-action.camera_select={camera}&advanced-camera-card-action.review",
                                     "mqtt_prefix": "frigate_b", "api_connection": "frigate_b_api",
                                     "rules": [rule("People", [ph["Pixel"]], objects=["person"], cooldown=0,
                                                    critical="priority")]}}},
        # The custom mark of BP1's instance 2 automation in tests/scenarios.py, on camera cam_f only.
        {"id": "excl_mark", "alias": "BP2 with a custom mark",
         "use_blueprint": {"path": "mtx26/frigate_smart_notifications.yaml",
                           "input": {"frigate_instance": fr["frigate_b"], "exclude_false_positives": True,
                                     "false_positive_label": "faux_positif",
                                     "mqtt_prefix": "frigate_b", "api_connection": "frigate_b_api",
                                     "rules": [rule("Mark", [ph["Tablet"]], cameras=["camera.frigate_b_cam_f"],
                                                    objects=["person"], cooldown=0)]}}},
        # Hides the alerts outside its hours; its only day is neither today, yesterday nor tomorrow.
        {"id": "hide", "alias": "BP2 hiding alerts outside the hours",
         "use_blueprint": {"path": "mtx26/frigate_smart_notifications.yaml",
                           "input": {"frigate_instance": fr["frigate_a"], "hide_outside_hours": True,
                                     "rules": [rule("Other day", [ph["Tablet"]], cameras=[a("cam_g")],
                                                    objects=["person"], cooldown=0, wait_for_ai=False,
                                                    days=[other_day()], start_time="00:00:00",
                                                    end_time="00:00:00")]}}},
        # Waits 60 s for the AI: its wake-up is still to come when Home Assistant restarts.
        {"id": "slow", "alias": "BP2 with a long wait",
         "use_blueprint": {"path": "mtx26/frigate_smart_notifications.yaml",
                           "input": {"frigate_instance": fr["frigate_a"], "max_wait": 60,
                                     "rules": [rule("Slow", [ph["Tablet"]], cameras=[a("cam_h")],
                                                    objects=["person"], cooldown=0)]}}},
        # Its only phone's device was removed from Home Assistant.
        {"id": "gone", "alias": "BP2 rule without a registered phone",
         "use_blueprint": {"path": "mtx26/frigate_smart_notifications.yaml",
                           "input": {"frigate_instance": fr["frigate_a"],
                                     "rules": [rule("Gone", ["0000deleteddevice0000000000000"], cameras=[a("cam_c")],
                                                    objects=["person"], cooldown=0)]}}},
        # Numeric id, as the automation editor writes it; camera "5"; a phone without notify action first.
        {"id": "1765700000000", "alias": "BP2 numeric id",
         "use_blueprint": {"path": "mtx26/frigate_smart_notifications.yaml",
                           "input": {"frigate_instance": fr["frigate_a"],
                                     "rules": [rule("Num", [ph["NoPush"], ph["Pixel"]], cameras=[a("5"), a("cam_e")],
                                                    objects=["person"], cooldown=0)]}}},
    ]


def examples():
    """The documented examples, loaded too (off): their inputs must pass Home Assistant's validation."""
    import glob
    import yaml
    found = []
    for path in sorted(glob.glob("/examples/frigate_smart_notifications/*.yaml")):
        with open(path) as f:
            item = yaml.safe_load(f)
        if isinstance(item, dict) and "use_blueprint" in item:
            name = path.rsplit("/", 1)[-1].removesuffix(".yaml")
            found.append({**item, "id": f"example_{name}", "initial_state": False})
    return found


async def load_automations(edit=False):
    with open("/config/automations.yaml", "w") as f:
        json.dump(automations(STATE["info"], edit) + examples(), f, indent=1)
    await cmd(call="automation.reload")
    await asyncio.sleep(1)


async def store_shift(auto, rid, seconds):
    """Moves a review's notification times into the past: the controlled clock of the delays."""
    store = STATE["store"]
    auto = f"id_{auto}"  # the blueprint's state key
    value = json.loads(json.dumps(store[auto]))
    review_ = value["reviews"][rid]
    review_["sent"] = {k: v - seconds for k, v in review_["sent"].items()}
    review_["seen"] -= seconds
    value["v"] += 1
    await cmd(event="frigate_smart_notifications_store", data={"key": auto, "value": value})
    await until(lambda: STATE["store"][auto]["v"] == value["v"], 10, "store shifted")


# ------------------------------------------------------------- scenarios
SCENARIOS = []


def scenario(sid, title, criteria):
    def wrap(fn):
        SCENARIOS.append((sid, title, criteria, fn))
        return fn
    return wrap


@scenario("S00", "Import : automatisations et exemples chargés", "#35 #36 import, validation des entrées")
async def s00(s):
    await cmd(info=True)
    autos = STATE["info"]["automations"]
    s.check(autos.get("std") == "on" and autos.get("excl") == "on" and autos.get("1765700000000") == "on",
            "test automations loaded and on")
    s.check("mobile_app_nopush" not in STATE["info"]["services"]
            and "mobile_app_pixel" in STATE["info"]["services"], "NoPush has no notify action")
    s.check(autos.get("example_standalone") == "off" and autos.get("example_with_object_filter") == "off",
            "documented examples pass the input validation")
    ROWS.append({"id": s.sid, "title": s.title, "criteria": s.criteria, "pushes": json.dumps(autos),
                 "why": None, "note": "", "ok": s.ok})


@scenario("S01", "Description à 3 s, sans filtre", "#37 #25 délai unique")
async def s01(s):
    review("a", "r01", "cam_a", [("e01", "person")])
    await s.at(3)
    describe("a", "e01", {"description": "Une personne sonne", "person": True})
    await s.at(6)
    got = s.record("r01")
    phones = sorted(p["phone"] for p in got)
    s.check([kind(p) for p in got if p["phone"] != "Broken"] == ["ring", "ring"], "one ring per phone")
    s.check(phones == ["Broken", "Pixel", "iPhone"], "Pixel, iPhone, Broken tried; deleted device skipped")
    s.check(all(2.5 <= s.t(p["t"]) <= 4.5 for p in got), "sent when the description arrives (about 3 s)")
    s.check(got and got[0]["message"] == "Une personne sonne", "AI text shown, no raw JSON")


@scenario("S02", "Fournisseur IA absent (provider_down)", "#26 provider_down, mode sans IA, 8 s")
async def s02(s):
    review("a", "r02", "cam_a", [("e02", "person")])
    for second in (2, 4, 6):  # updates must not push the deadline back
        await s.at(second)
        review("a", "r02", "cam_a", [("e02", "person")], kind="update")
    await s.at(11)
    got = [p for p in s.record("r02") if p["phone"] == "Pixel"]
    s.check(len(got) == 1 and 7.5 <= s.t(got[0]["t"]) <= 9.5, "classic alert once, at the 8 s deadline")
    s.check(got and got[0]["message"] == "person", "classic text (objects), no invented verdict")


@scenario("S03", "Doublons MQTT et priorités", "#39 normale → prioritaire → doublon → normale → prioritaire")
async def s03(s):
    review("a", "r03", "cam_b", [("e03", "person")])
    describe("a", "e03", {"description": "Quelqu'un", "person": True})
    await s.at(1)
    review("a", "r03", "cam_b", [("e03", "person")])  # duplicate new
    await s.at(3)
    describe("a", "e03", {"description": "Livreur avec un colis", "person": False, "delivery": True})
    await s.at(5)
    describe("a", "e03", {"description": "Livreur avec un colis", "person": False, "delivery": True})
    await s.at(7)
    describe("a", "e03", {"description": "Le livreur repart", "person": True})
    await s.at(10)
    describe("a", "e03", {"description": "Le livreur revient", "delivery": True})
    await s.at(13)
    got = [p for p in s.record("r03") if p["phone"] == "iPhone"]
    s.check([kind(p) for p in got] == ["ring", "critical", "update", "update"],
            "ring, one critical rise, duplicate ignored, quiet fall, no second rise")


@scenario("S04", "Actualisations à moins de 2 s", "#25 min_update_interval")
async def s04(s):
    review("a", "r04", "cam_a", [("e04", "person")])
    describe("a", "e04", {"description": "Première", "person": True})
    await s.at(3)
    describe("a", "e04", {"description": "Deuxième", "person": True})
    await s.at(3.5)
    describe("a", "e04", {"description": "Troisième", "person": True})
    await s.at(7)
    got = [p for p in s.record("r04") if p["phone"] == "Pixel"]
    s.check([kind(p) for p in got] == ["ring", "update", "update"], "two quiet updates")
    s.check(len(got) == 3 and got[2]["t"] - got[1]["t"] >= 1.9 and got[2]["message"] == "Troisième",
            "the last one waits for the 2 s interval and shows the latest text")


@scenario("S05", "Détection promue en alerte", "#25 passage de détection à alerte")
async def s05(s):
    review("a", "r05", "cam_a", [("e05", "car")], severity="detection")
    describe("a", "e05", {"description": "Une voiture", "car": True})
    await s.at(2)
    s.check(not pushes("r05", s.t0), "detection: nothing")
    review("a", "r05", "cam_a", [("e05", "car")], kind="update", severity="alert")
    await s.at(4)
    got = s.record("r05")
    s.check(any(p["phone"] == "Pixel" for p in got), "alert: sent")


@scenario("S06", "Délai commun : 0 puis 9 min, puis 11 min", "#38 deux caméras, horloge contrôlée")
async def s06(s):
    review("a", "r06a", "cam_c", [("e06a", "person")])
    await s.at(2)
    first = [p for p in pushes("r06a", s.t0) if p["phone"] == "Tablet"]
    s.check(len(first) == 1, "first review sent at once (no AI wait in this rule)")
    await store_shift("std", "r06a", 9 * 60)
    review("a", "r06b", "cam_d", [("e06b", "person")])
    await s.at(4)
    s.check(not pushes("r06b", s.t0), "other camera of the rule 9 min later: held by the delay")
    s.check(why("r06b") and why("r06b")[1] == "delay", "reason: delay")
    review("a", "r06a", "cam_c", [("e06a", "person")], kind="update")
    describe("a", "e06a", "Une personne attend.")
    await s.at(6)
    s.check([kind(p) for p in pushes("r06a", s.t0 + 4)] == ["update"], "the current review is still updated")
    await store_shift("std", "r06a", 2 * 60)
    review("a", "r06c", "cam_d", [("e06c", "person")])
    await s.at(8)
    s.record("r06c")
    s.check(len(pushes("r06c", s.t0)) == 1, "11 min after: sent")


@scenario("S07", "Filtre actif : description 3 s, confirmation BP1 5 s", "#25 horloge, #34 contrat")
async def s07(s):
    review("b", "r07", "cam_a", [("e07", "person")])
    await s.at(3)
    describe("b", "e07", {"description": "Passage", "person": True})
    await s.at(5)
    confirm("b", "e07")
    await s.at(5.1)
    confirm("b", "e07")  # QoS 1 duplicate
    await s.at(8.5)
    got = s.record("r07", "excl")
    s.check(len(got) == 1 and 4.5 <= s.t(got[0]["t"]) <= 6.5, "one send when BP1 confirms (about 5 s)")


@scenario("S08", "Filtre actif, BP1 absent", "#25 no_confirmation par défaut, 8 s")
async def s08(s):
    review("b", "r08", "cam_a", [("e08", "person")])
    await s.at(3)
    describe("b", "e08", {"description": "Passage", "person": True})
    await s.at(11)
    got = s.record("r08", "excl")
    s.check(len(got) == 1 and 7.5 <= s.t(got[0]["t"]) <= 9.5, "unmarked object allowed at the deadline")


@scenario("S09", "Filtre actif, objet marqué et confirmé", "#26 bp2_cases rejected")
async def s09(s):
    review("b", "r09", "cam_a", [("e09", "person")])
    describe("b", "e09", {"description": "Ombre", "person": False})
    mark("b", "e09", "false_positive")
    await s.at(2)
    confirm("b", "e09")
    await s.at(10)
    s.record("r09", "excl")
    s.check(not pushes("r09", s.t0), "nothing sent, even after the deadline")


@scenario("S10", "Ordre inversé : confirmation et description avant la revue",
          "#37 objet pas encore dans une revue publiée")
async def s10(s):
    review("b", "r10", "cam_a", [("e10", "person")], publish=False)
    del FRIGATE["b"]["reviews"]["r10"]  # Frigate has not saved the object in its review yet
    describe("b", "e10", {"description": "Passage", "person": True})
    await s.at(1)
    confirm("b", "e10")
    await s.at(2)
    s.check(not [c for c in CALLS if c["t"] >= s.t0 and c["path"].startswith("review/")],
            "no review read before its message (no 404)")
    review("b", "r10", "cam_a", [("e10", "person")])
    await s.at(4)
    got = s.record("r10", "excl")
    s.check(len(got) == 1 and s.t(got[0]["t"]) <= 3.5, "sent as soon as the review arrives")


@scenario("S11", "Correction tardive après la fin : retrait par appareil", "#26 after_review_end, #39 retrait")
async def s11(s):
    review("b", "r11", "cam_a", [("e11a", "person"), ("e11b", "person")])
    for e in ("e11a", "e11b"):
        describe("b", e, {"description": "Passage", "person": True})
        confirm("b", e)
    await s.at(2)
    review("b", "r11", "cam_a", [], kind="end", end=now())
    await s.at(3)
    mark("b", "e11a", "false_positive")
    describe("b", "e11a", {"description": "Ombre", "person": False})
    confirm("b", "e11a")
    await s.at(5)
    s.check(loud("r11", s.t0) == ["ring"], "one person still unmarked: kept (a quiet update may show the other one)")
    mark("b", "e11b", "false_positive")
    describe("b", "e11b", {"description": "Reflet", "person": False})
    confirm("b", "e11b")
    await s.at(7)
    s.check(loud("r11", s.t0) == ["ring", "withdraw"], "all marked: withdrawn")
    mark("b", "e11b", None)
    describe("b", "e11b", {"description": "Finalement une personne", "person": True})
    confirm("b", "e11b")
    await s.at(9)
    s.record("r11", "excl")
    s.check(loud("r11", s.t0) == ["ring", "withdraw", "ring"], "mark lifted: examined again")


@scenario("S12", "Mode autonome : marque ignorée, jamais de retrait", "#26 bp2_cases exclude_marked false")
async def s12(s):
    review("a", "r12", "cam_a", [("e12", "person")])
    describe("a", "e12", {"description": "Passage", "person": True})
    await s.at(2)
    mark("a", "e12", "false_positive")
    describe("a", "e12", {"description": "Ombre", "person": False})
    await s.at(5)
    got = [p for p in s.record("r12") if p["phone"] == "Pixel"]
    s.check([kind(p) for p in got] == ["ring", "update"], "no withdrawal, quiet text update")


@scenario("S13", "Même caméra sur deux instances", "#37 deux instances, caméras homonymes")
async def s13(s):
    review("a", "r13a", "cam_a", [("e13a", "car")])
    describe("a", "e13a", {"description": "Voiture", "car": True})
    review("b", "r13b", "cam_a", [("e13b", "car")])  # instance b's rule only wants people
    pub("frigate/reviews", {"type": "new", "after": {"id": "r13x", "camera": "cam_zz", "severity": "alert",
                                                    "data": {"detections": ["e13x"], "objects": ["person"]}}})
    # A person on instance b's cam_a: instance a's rule takes people on its cam_a, only the instance differs.
    review("b", "r13c", "cam_a", [("e13c", "person")])
    describe("b", "e13c", {"description": "Passage", "person": True})
    confirm("b", "e13c")
    await s.at(10)
    s.record("r13a")
    s.check(len([p for p in pushes("r13a", s.t0) if p["phone"] == "Pixel"]) == 1, "instance a notified")
    s.check(not pushes("r13b", s.t0) and not pushes("r13x", s.t0), "instance b rule and unknown camera: nothing")
    s.check(all(c["instance"] == "a" for c in CALLS if "e13a" in c["path"]), "instance a API only for its review")
    tag_b = f"frigate-{STATE['info']['frigate']['frigate_b'][-8:]}-r13c"
    s.check([(p["phone"], p["data"].get("tag")) for p in pushes("r13c", s.t0) if kind(p) != "update"] == [("Pixel", tag_b)],
            "instance b person: instance b's automation only (no iPhone, no Broken from instance a)")
    s.check(any("e13c" in c["path"] for c in CALLS) and all(c["instance"] == "b" for c in CALLS if "e13c" in c["path"]),
            "instance b API only for its review")


@scenario("S14", "Panne de l'API Frigate", "#40 panne API, reprises bornées")
async def s14(s):
    FRIGATE["a"]["down"] = True
    start = len(CALLS)
    review("a", "r14", "cam_b", [("e14", "person")])
    await s.at(12)
    FRIGATE["a"]["down"] = False
    got = [p for p in s.record("r14") if p["phone"] == "Pixel"]
    calls = [c for c in CALLS[start:] if c["status"] == 500]
    s.check(len(got) == 1 and got[0]["message"] == "person", "classic alert without the API (no exclusion)")
    s.check(2 <= len(calls) <= 6, f"bounded retries ({len(calls)} failed calls)")


@scenario("S15", "Charges utiles Companion", "#39 tag, revue exacte, boutons")
async def s15(s):
    review("a", "r15", "cam_a", [("e15a", "car"), ("e15b", "person")])
    describe("a", "e15b", {"description": "Livraison", "person": False, "delivery": True})
    describe("a", "e15a", {"description": "Voiture garée", "car": True})
    await s.at(3)
    got = s.record("r15")
    p = next((p for p in got if p["phone"] == "iPhone"), None)
    s.check(p is not None, "sent")
    if p:
        d = p["data"]
        s.check(d["tag"] == f"frigate-{STATE['info']['frigate']['frigate_a'][-8:]}-r15" and len(d["tag"]) <= 64
                and d["group"] == "frigate-cam_a", "short tag per instance and review")
        s.check("/notifications/r15/review_preview.gif" in d["url"] and d["url"] == d["clickAction"],
                "touch opens the exact review, not an object clip")
        s.check(d["image"].endswith("/notifications/e15b/snapshot.jpg"), "image of the priority object")
        s.check([b["title"] for b in d["actions"]] == ["Live"] and d["actions"][0]["uri"] == "entity_id:camera.frigate_a_cam_a",
                "no review page set: no Video button (never an object clip, no /vod/), live")
        s.check(d["push"]["interruption-level"] == "critical", "critical for a priority (rule setting)")
    with open(f"{OUT}/payloads.json", "w") as f:
        json.dump([q for q in PUSHES if q["data"].get("tag", "").endswith(("-r15", "-r03", "-r11"))], f,
                  indent=1, ensure_ascii=False)


@scenario("S16", "Jeu #26 : variantes compact et spaced", "#26 bp2_cases, structure_cases")
async def s16(s):
    contract = json.load(open("/tests/fixtures/contract-26.json"))
    cases = [(row.get("answer", row.get("raw")), row.get("sub_label"), row.get("exclude_marked", True), row["expect"])
             for row in contract["bp2_cases"]["rows"]]
    n = 0
    for spaced in (False, True):
        for answer, sub_label, exclusion, expect in cases:
            n += 1
            rid, eid, inst = f"r16-{n}", f"e16-{n}", "b" if exclusion else "a"
            review(inst, rid, "cam_a", [(eid, "person")], publish=False)
            mark(inst, eid, sub_label)
            describe(inst, eid, answer, publish=False, spaced=spaced)
            review(inst, rid, "cam_a", [(eid, "person")])
            if exclusion:
                confirm(inst, eid)
            await asyncio.sleep(2.5)
            got = [p for p in pushes(rid) if p["phone"] == "Pixel"]
            variant = "spaced" if spaced else "compact"
            if "skipped" in expect:
                s.check(not got, f"{variant} {expect}")
            else:
                want = "critical" if "priority" in expect else "ring"
                s.check([kind(p) for p in got] == [want], f"{variant} {expect}")
                if "text shown" in expect:
                    s.check(got and got[0]["message"] == answer, f"{variant} text shown")
    for i, raw in enumerate(contract["structure_cases"]["raw"]):
        rid, eid = f"r16-s{i}", f"e16-s{i}"
        review("a", rid, "cam_a", [(eid, "person")], publish=False)
        describe("a", eid, raw, publish=False)
        review("a", rid, "cam_a", [(eid, "person")])
        await asyncio.sleep(2.5 if raw else 9.5)
        got = [p for p in pushes(rid) if p["phone"] == "Pixel"]
        want = contract["structure_cases"]["bp2_text"][i]
        want = "person" if want == "classic alert text" else want
        s.check([kind(p) for p in got] == ["ring"] and got[0]["message"] == want, f"structure {i}: {want!r}")
    ROWS.append({"id": s.sid, "title": s.title, "criteria": s.criteria,
                 "pushes": f"{n} bp2_cases + {len(contract['structure_cases']['raw'])} structure_cases",
                 "why": None, "note": "", "ok": s.ok})


@scenario("S20", "Automatisation BP1 désactivée : exclusion suspendue", "#35 #41 détection de BP1 (état on/off)")
async def s20(s):
    await cmd(call="automation.turn_off", data={"entity_id": "automation.bp1_stub"})
    review("b", "r20", "cam_a", [("e20", "person")], publish=False)
    mark("b", "e20", "false_positive")
    describe("b", "e20", {"description": "Ombre", "person": False}, publish=False)
    review("b", "r20", "cam_a", [("e20", "person")])
    await s.at(3)
    await cmd(call="automation.turn_on", data={"entity_id": "automation.bp1_stub"})
    got = s.record("r20", "excl")
    s.check(len(got) == 1 and s.t(got[0]["t"]) < 2, "BP1 off: the stale mark is ignored, no wait")


@scenario("S21", "Cache nginx de Frigate (5 s)", "lectures avec X-Cache-Bypass")
async def s21(s):
    fresh = [c for c in CALLS if not c.get("cached") and c.get("method") != "POST"]
    s.check(fresh and all(c.get("bypass") for c in fresh), f"all {len(fresh)} API reads bypass the cache")
    s.check(not any(c.get("cached") for c in CALLS), "no answer served from the cache")
    # The imitation itself: without the header, a changed answer stays stale for 5 s.
    import aiohttp
    async with aiohttp.ClientSession() as http:
        url = "http://127.0.0.1:8080/a/api/event_ids?ids=e21"
        FRIGATE["a"]["events"]["e21"] = {"id": "e21", "camera": "cam_a", "label": "person", "sub_label": None,
                                         "data": {"description": "old"}}
        await (await http.get(url)).json()
        FRIGATE["a"]["events"]["e21"]["data"]["description"] = "new"
        stale = await (await http.get(url)).json()
        fresh = await (await http.get(url, headers={"X-Cache-Bypass": "1"})).json()
    s.check(stale[0]["data"]["description"] == "old" and fresh[0]["data"]["description"] == "new",
            "simulated nginx cache: stale without the header, fresh with it")
    ROWS.append({"id": s.sid, "title": s.title, "criteria": s.criteria, "pushes": f"{len(fresh)} reads",
                 "why": None, "note": "", "ok": s.ok})


async def numeric(s, rid, cam):
    """Automation with a numeric id; NoPush (no notify action) comes before Pixel."""
    review("a", rid, cam, [(f"e{rid}", "person")])
    describe("a", f"e{rid}", {"description": "Passage"})
    await s.at(3)
    review("a", rid, cam, [(f"e{rid}", "person")], kind="update")
    await s.at(6)
    pixel = [kind(p) for p in pushes(rid, s.t0) if p["phone"] == "Pixel"]
    s.check(pixel == ["ring"], f"Pixel served once despite NoPush before it ({pixel})")
    kept = ((STATE["store"] or {}).get("id_1765700000000") or {}).get("reviews", {}).get(rid) or {}
    s.check(set(kept.get("phones", {})) == {STATE["info"]["phones"]["NoPush"], STATE["info"]["phones"]["Pixel"]},
            "state kept under a non-numeric key, both phones recorded")
    s.record(rid, "1765700000000")


@scenario("S22", "Id numérique, téléphone sans notify", "identifiant d'automatisation numérique, téléphone sans action de notification")
async def s22(s):
    await numeric(s, "r22", "cam_e")


@scenario("S24", "Caméra nommée « 5 »", "noms de caméra numériques")
async def s24(s):
    await numeric(s, "r24", "5")


@scenario("S23", "Plus de 30 revues, revue ancienne inconnue", "plafond de 30 revues, revue inconnue terminée")
async def s23(s):
    review("a", "r23", "cam_b", [("e23", "person")])
    describe("a", "e23", {"description": "Passage"})
    await s.at(2)
    for i in range(31):  # alerts no rule takes (dog): kept, never notified
        review("a", f"r23d{i:02}", "cam_b", [(f"e23d{i:02}", "dog")])
        await asyncio.sleep(0.2)
    # Any key ending in std: a red replay of an older version keys the state "std".
    std = lambda: next((v for k, v in (STATE["store"] or {}).items() if k.endswith("std")), {}).get("reviews", {})
    await until(lambda: "r23d30" in std(), 30, "dogs kept")
    reviews = std()
    size = len(json.dumps(STATE["store"]))
    s.check(len(reviews) <= 30 and "r23" in reviews,
            f"{len(reviews)} reviews kept, the notified one among them (whole state {size} bytes)")
    review("a", "r23", "cam_b", [("e23", "person")], kind="update")
    await asyncio.sleep(3)
    s.check(loud("r23", s.t0).count("ring") == 3, "no second ring after 31 newer reviews")
    review("a", "r23old", "cam_b", [("e23old", "person")], publish=False)
    describe("a", "e23old", {"description": "Passage"}, publish=False)
    review("a", "r23old", "cam_b", [], kind="end", end=now() - 600)
    await asyncio.sleep(3)
    s.check(pushes("r23old", s.t0) == [], "a review over for 10 min and never seen: not notified late")
    s.record("r23")


@scenario("S25", "Script d'envoi absent", "script d'envoi absent : arrêt avec erreur")
async def s25(s):
    await cmd(remove="script.frigate_smart_notifications_send")
    review("a", "r25", "cam_a", [("e25", "person")])
    describe("a", "e25", {"description": "Passage"})
    await asyncio.sleep(3)
    s.check(pushes("r25", s.t0) == [], "nothing sent, the run stops with an error")
    # A reload keeps an unchanged script and does not write its state back: write it here.
    await cmd(state={"entity": "script.frigate_smart_notifications_send", "state": "off"})
    s.record("r25")


@scenario("S26", "Confirmation BP1 pendant une détection, puis promotion", "#37 confirmation gardée jusqu'à la promotion")
async def s26(s):
    review("b", "r26", "cam_a", [("e26", "person")], severity="detection")
    describe("b", "e26", {"description": "Passage"})
    confirm("b", "e26")
    await s.at(2)
    review("b", "r26", "cam_a", [("e26", "person")], kind="update", severity="alert")
    await s.at(5)
    got = pushes("r26", s.t0)
    s.check(len(got) == 1 and s.t(got[0]["t"]) < 4, "confirmation kept: sent at the promotion, not at 8 s")
    d = got[0]["data"] if got else {}
    page = "/lovelace/cameras?advanced-camera-card-action.camera_select=cam_a&advanced-camera-card-action.review"
    s.check(d.get("url") == d.get("clickAction") == page and all(b["title"] != "Video" for b in d.get("actions", [])),
            "reviews page set: touch opens the camera's reviews in the app, no duplicate Video button")
    s.record("r26", "excl")


@scenario("S27", "Marque personnalisée partagée avec BP1", "#41 marque faux_positif dans BP1 et BP2")
async def s27(s):
    # faux_positif is what BP1 writes with false_positive_label: faux_positif (tests/scenarios.py, scope group).
    for rid, sub_label in (("r27a", "faux_positif"), ("r27b", None)):
        eid = "e" + rid[1:]
        review("b", rid, "cam_f", [(eid, "person")], publish=False)
        mark("b", eid, sub_label)
        describe("b", eid, {"description": "Passage", "person": sub_label is None}, publish=False)
        review("b", rid, "cam_f", [(eid, "person")])
        confirm("b", eid)
    await s.at(10)  # past the 8 s wait
    marked, clean = pushes("r27a", s.t0), pushes("r27b", s.t0)
    s.check(not [p for p in marked if p["phone"] == "Tablet"] and why("r27a", "excl_mark") == ["rejected"],
            "BP2 set to faux_positif: object marked faux_positif excluded, even after the deadline")
    s.check([kind(p) for p in clean if p["phone"] == "Tablet"] == ["ring"], "same automation, unmarked object: sent")
    s.check([kind(p) for p in marked if p["phone"] == "Pixel"] == ["ring"],
            "BP2 set to false_positive (other automation): faux_positif is not its mark, sent")
    s.record("r27a", "excl_mark")


@scenario("S28", "Confirmation BP1 avant le message de description", "#37 confirmation puis description")
async def s28(s):
    objects = {"r28a": None, "r28b": "false_positive"}
    for rid in objects:
        review("b", rid, "cam_a", [("e" + rid[1:], "person")])
    await s.at(2)
    for rid, sub_label in objects.items():  # Frigate saved the description, BP1 confirmed, the message is late
        mark("b", "e" + rid[1:], sub_label)
        describe("b", "e" + rid[1:], {"description": "Passage", "person": sub_label is None}, publish=False)
        confirm("b", "e" + rid[1:])
    await s.at(4)
    for rid in objects:
        describe("b", "e" + rid[1:], FRIGATE["b"]["events"]["e" + rid[1:]]["data"]["description"])
    await s.at(5.5)
    s.check(why("r28a", "excl") == ["allowed"], f"the description message keeps the earlier confirmation ({why('r28a', 'excl')})")
    await s.at(10)
    got = [p for p in pushes("r28a", s.t0) if kind(p) != "update"]
    s.check(len(got) == 1 and 1.5 <= s.t(got[0]["t"]) <= 3.5,
            "unmarked: one ring at the confirmation, before the description message and the 8 s deadline")
    s.check(not pushes("r28b", s.t0), "marked: nothing, before or after the description message")
    s.record("r28a", "excl")


def logged(text):
    """Lines of Home Assistant's log (its config directory, shared with this container) holding text."""
    try:
        with open("/config/home-assistant.log", encoding="utf-8", errors="replace") as f:
            return [line for line in f if text in line]
    except OSError:
        return []


def viewed(rid):
    return [c for c in CALLS if c.get("method") == "POST" and rid in (c.get("ids") or [])]


@scenario("S29", "Alertes hors horaires marquées revues dans Frigate", "#16 option hide_outside_hours")
async def s29(s):
    review("a", "r29", "cam_g", [("e29", "person")])
    review("a", "r29p", "cam_g", [("e29p", "person")])
    describe("a", "e29p", {"description": "Un livreur dépose un colis", "delivery": True})
    await s.at(2)
    s.check(not viewed("r29"), "not hidden while the alert is going on")
    review("a", "r29", "cam_g", [], kind="end", end=now())
    review("a", "r29p", "cam_g", [], kind="end", end=now())
    await s.at(4)
    review("a", "r29", "cam_g", [], kind="end", end=now())  # a later message: hidden once only
    await s.at(6)
    s.record("r29", "hide")
    s.check([c["status"] for c in viewed("r29")] == [200], "ended outside the hours: marked reviewed, once")
    s.check(not pushes("r29", s.t0), "nothing sent outside the hours")
    s.check(not viewed("r29p") and [kind(p) for p in pushes("r29p", s.t0)] == ["ring"],
            "priority (delivery) outside the hours: sent and kept unreviewed")


@scenario("S30", "Lecture de l'API en échec, puis échéance", "relance de lecture à 2 s, puis échéance à 8 s")
async def s30(s):
    FRIGATE["a"]["fail"] = 1  # the first read answers 500, the next ones 200
    review("a", "r30", "cam_a", [("e30", "person")])
    await s.at(1)
    review("a", "r30", "cam_a", [("e30", "person")], kind="update")  # read, no description yet
    await s.at(11)
    got = [p for p in s.record("r30") if p["phone"] == "Pixel"]
    s.check(len(got) == 1 and 7.5 <= s.t(got[0]["t"]) <= 9.5,
            "classic alert at the 8 s deadline, not left to the review's next message")


@scenario("S31", "Capteur d'état absent", "capteur d'état absent : arrêt immédiat avec erreur")
async def s31(s):
    saved = STATE["store"]
    errors = len(logged("sensor.frigate_smart_notifications is missing"))
    await cmd(remove="sensor.frigate_smart_notifications")
    start = len(CALLS)
    review("a", "r31", "cam_a", [("e31", "person")])
    describe("a", "e31", {"description": "Passage"})
    await asyncio.sleep(3)
    s.check(pushes("r31", s.t0) == [], "nothing sent: each message would read an empty state and ring again")
    s.check(not [c for c in CALLS[start:] if "e31" in c["path"]], "stopped before any read, without the 5 s wait")
    s.check(len(logged("sensor.frigate_smart_notifications is missing")) > errors, "error in Home Assistant's log")
    await cmd(state={"entity": "sensor.frigate_smart_notifications", "state": str(len(saved)),
                     "attributes": {"store": saved}})
    s.record("r31")


@scenario("S32", "Règle dont les téléphones ont disparu", "règle sans téléphone enregistré : avertissement au journal")
async def s32(s):
    before = len(logged("has no registered phone"))
    review("a", "r32", "cam_c", [("e32", "person")])
    await s.at(3)
    s.check(why("r32", "gone") == ["no phone"], f"status no phone ({why('r32', 'gone')})")
    lines = logged("has no registered phone")
    s.check(len(lines) == before + 1 and "Gone" in lines[-1], "one warning naming the rule, for the new review")
    review("a", "r32", "cam_c", [("e32", "person")], kind="update")
    await s.at(5)
    s.check(len(logged("has no registered phone")) == before + 1, "not repeated at the review's next message")
    s.record("r32", "gone")


@scenario("S17", "Avant redémarrage : envois, attentes en cours, fins manquées", "#35 #39 conservation, #34 reprise")
async def s17(s):
    review("a", "r17a", "cam_a", [("e17a", "person")])
    describe("a", "e17a", {"description": "Avant le redémarrage", "person": True})
    review("a", "r17n", "cam_a", [("e17n", "person")])  # notified, then over and described anew while HA is stopped
    describe("a", "e17n", {"description": "Avant le redémarrage"})
    review("a", "r17h", "cam_g", [("e17h", "person")])  # outside the hours, going on when HA restarts
    await s.at(2)
    review("a", "r17b", "cam_b", [("e17b", "person")])  # waits 8 s for the AI: deadline over when HA is back
    review("a", "r17w", "cam_h", [("e17w", "person")])  # waits 60 s: its wake-up dies with the restart
    MARK["r17w"] = now()
    await s.at(3)
    s.record("r17a")
    sent = lambda rid: [p["phone"] for p in pushes(rid, s.t0)]
    s.check(sent("r17a").count("Pixel") == 1 and sent("r17n").count("Pixel") == 1, "sent before the restart")
    s.check(not sent("r17b") and not sent("r17w"), "two reviews still wait for the AI")
    # What Home Assistant misses while it is stopped: only Frigate's API tells it.
    review("a", "r17h", "cam_g", [], kind="end", end=now(), publish=False)
    review("a", "r17n", "cam_a", [], kind="end", end=now() - 300, publish=False)
    describe("a", "e17n", {"description": "Pendant l'arrêt"}, publish=False)
    for rid, cam, age in (("r17u", "cam_g", 300), ("r17v", "cam_g", 300), ("r17o", "cam_g", 7200),
                          ("r17l", "cam_b", 300)):
        eid = rid.replace("r", "e")
        review("a", rid, cam, [(eid, "person")], kind="end", end=now() - age, publish=False)
        if rid != "r17l":  # r17l waits for the AI: it must still be late at its deadline
            describe("a", eid, {"description": "Pendant l'arrêt"}, publish=False)
    FRIGATE["a"]["viewed"].add("r17v")
    MARK["stopped"] = now()


@scenario("S18", "Après redémarrage : revues relues dans Frigate", "#35 #39 état conservé, #34 reprise au démarrage")
async def s18(s):
    got = lambda rid, phone="Pixel": [p for p in PUSHES if p["data"].get("tag", "").endswith("-" + rid)
                                      and p["phone"] == phone and p["t"] >= MARK["stopped"]]
    for what, cond in (("reviews read again", lambda: viewed("r17h") and viewed("r17u")),
                       ("interrupted wait resumed", lambda: got("r17b")),
                       ("late review at its deadline", lambda: why("r17l") == ["late", "no match"])):
        try:
            await until(cond, 30, what)
        except TimeoutError:
            pass
    await asyncio.sleep(2)
    lists = [c for c in CALLS if c["path"].startswith("review?") and c["t"] >= MARK["stopped"]]
    s.check(any("reviewed=0" in c["path"] and c.get("bypass") for c in lists),
            "unreviewed reviews read from Frigate after the start, past its cache")
    s.check([c["status"] for c in viewed("r17h")] == [200],
            "kept, ended outside the hours while HA was stopped: marked reviewed, once")
    s.check([c["status"] for c in viewed("r17u")] == [200],
            "never seen, over for 5 min outside the hours: marked reviewed, once")
    s.check(not viewed("r17v"), "already reviewed in Frigate: not read again")
    s.check(not viewed("r17o"), "over for 2 h: older than what is read again")
    s.check(not got("r17l") and why("r17l") == ["late", "no match"],
            f"never seen, over for 5 min in the hours: not rung late, even at its deadline ({why('r17l')})")
    s.check(not [p for p in PUSHES if p["data"].get("tag", "").endswith("-r17n") and p["t"] >= MARK["stopped"]],
            "notified, then over for 5 min with a new description: neither rung nor updated late")
    s.check(len(got("r17b")) == 1, "the wait interrupted by the restart is resumed: notified without a new message")
    review("a", "r17a", "cam_a", [("e17a", "person")], kind="update")
    describe("a", "e17a", {"description": "Avant le redémarrage", "person": True})
    review("a", "r17b", "cam_b", [("e17b", "person")], kind="update")
    await asyncio.sleep(3)
    s.check(not got("r17a") and len(got("r17b")) == 1,
            "no new ring at the next messages of the reviews already notified")
    try:
        await until(lambda: got("r17w", "Tablet"), max(1, MARK["r17w"] + 70 - now()), "long wait")
    except TimeoutError:
        pass
    late = [round(p["t"] - MARK["r17w"]) for p in got("r17w", "Tablet")]
    s.check(len(late) == 1 and 58 <= late[0] <= 66,
            f"a wake-up still to come when HA restarted is armed again: notified at its 60 s deadline ({late})")
    s.record("r17b")


@scenario("S19", "Modifier une seule règle puis recharger", "#35 #36 édition, recharge")
async def s19(s):
    await load_automations(edit=True)
    review("a", "r19a", "cam_a", [("e19a", "person")])
    describe("a", "e19a", {"description": "Règle 1", "person": True})
    review("a", "r19b", "cam_d", [("e19b", "person")])
    await s.at(3)
    s.record("r19a")
    s.check(sorted(p["phone"] for p in pushes("r19a", s.t0)) == ["Broken", "Pixel", "iPhone"], "rule 1 unchanged")
    s.check(sorted(p["phone"] for p in pushes("r19b", s.t0)) in (["Pixel", "Tablet"], []),
            "rule 2 now also targets Pixel (or held by its delay)")


async def restart_home_assistant():
    STATE["ready"] = False
    client.publish("bp2test/ready", "", qos=1, retain=True)
    await asyncio.sleep(1)
    pub("bp2test/cmd", {"call": "homeassistant.restart", "id": -1})
    print("== Home Assistant restarts", flush=True)
    await asyncio.sleep(5)
    await until(lambda: STATE["ready"], 240, "Home Assistant back")
    await asyncio.sleep(2)


async def run():
    only = [x for x in os.environ.get("ONLY", "").split(",") if x]
    # Consecutive scenarios: S17 to S19, on each side of the restart, stay together.
    part, parts = map(int, os.environ.get("PART", "1/1").split("/"))
    if not 1 <= part <= parts:
        raise SystemExit(f"PART={part}/{parts}")
    count = len(SCENARIOS)
    for sid, title, criteria, fn in SCENARIOS[count * (part - 1) // parts:count * part // parts]:
        if only and sid not in only:
            continue
        if sid == "S18":
            await restart_home_assistant()
        print(f"== {sid} {title} [{criteria}]", flush=True)
        s = Scenario(sid, title, criteria)
        try:
            await fn(s)
        except Exception as exc:  # noqa: BLE001 - a scenario failure is reported, the others go on
            s.check(False, f"exception {exc!r}")
        await asyncio.sleep(1)


async def main():
    global LOOP
    LOOP = asyncio.get_running_loop()
    app = web.Application()
    app.router.add_get("/{inst}/api/{path:.*}", api)
    app.router.add_post("/{inst}/api/{path:.*}", api_post)
    app.router.add_post("/push", push)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8080).start()
    client.on_message = on_message
    client.connect("bp2-mqtt", 1883)
    for topic in ("bp2test/store", "bp2test/info", "bp2test/ready", "bp2test/ack"):
        client.subscribe(topic, qos=1)
    threading.Thread(target=client.loop_forever, daemon=True).start()
    await until(lambda: STATE["ready"] and STATE["info"], 180, "Home Assistant ready")
    await cmd(info=True)
    print("phones:", sorted(STATE["info"]["phones"]), flush=True)
    await load_automations()
    await run()
    # Frigate names an object's review only in its review messages: BP2 never asks by object.
    if by_object := [c["path"] for c in CALLS if c["path"].startswith("review/event/")]:
        FAILED.append(f"reviews looked up by object: {by_object}")
    with open(f"{OUT}/rows.json", "w") as f:
        json.dump(ROWS, f, indent=1, ensure_ascii=False)
    with open(f"{OUT}/calls.json", "w") as f:
        json.dump(CALLS, f, indent=1)
    with open(f"{OUT}/journal.txt", "w") as f:
        f.write(journal())
    with open(f"{OUT}/pushes.json", "w") as f:
        json.dump(PUSHES, f, indent=1, ensure_ascii=False)
    print(f"\n{len(FAILED)} failed check(s)", *FAILED, sep="\n", flush=True)
    await runner.cleanup()
    sys.exit(1 if FAILED else 0)


asyncio.run(main())
