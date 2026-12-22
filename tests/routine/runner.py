"""Replays the daily routine scenarios against a real Home Assistant (tests/run_routine.sh).

Runs in the mock container of the internal test network: receives the pushes
of the fake Companion phones, drives Home Assistant through the harness
integration (tests/routine/config/custom_components/routine_test) and moves
its clock to the reminder times, midnight and across restarts. Writes the
scenario table and the pushes to the output directory.
"""
import asyncio
import datetime as dt
import json
import sys
import time
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

OUT = sys.argv[1] if len(sys.argv) > 1 else "/out"
HA = "http://routine-ha:8123/api/routine_test"
TZ = ZoneInfo("Europe/Paris")
LIST = "todo.routines"
PUSHES: list[dict] = []
ROWS: list[dict] = []
CLOCK = {"offset": 0.0}  # Home Assistant's clock minus the real one
PHONES: dict = {}


async def push(request):
    body = await request.json()
    PUSHES.append({"t": fake_now(), "phone": body.get("push_token", "").removeprefix("token-"),
                   "title": body.get("title"), "message": body.get("message"), "data": body.get("data") or {}})
    return web.json_response({"rateLimits": {"successful": 1, "errors": 0, "maximum": 500,
                                             "resetsAt": "2026-12-22T00:00:00Z"}}, status=201)


# ---------------------------------------------------------------- Home Assistant
async def ha(**cmd):
    async with aiohttp.ClientSession() as session:
        async with session.post(HA, json=cmd, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            return await resp.json()


async def wait_ready(old_boot=None, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        try:
            info = (await ha())["info"]
            if info["ready"] and info["boot"] != old_boot and len(info["phones"]) == 2:
                return info
        except (aiohttp.ClientError, asyncio.TimeoutError):
            pass
        await asyncio.sleep(1)
    raise TimeoutError("Home Assistant not ready")


def fake_now():
    return time.time() + CLOCK["offset"]


def at(day, hms):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time.fromisoformat(hms), TZ)


async def set_clock(when, now=True):
    """Moves Home Assistant's clock to `when` now, or only from its next start."""
    await ha(clock=when.timestamp(), now=now)
    if now:
        CLOCK["offset"] = when.timestamp() - time.time()


async def sleep_until(when, margin=0.0):
    await asyncio.sleep(max(when.timestamp() + margin - fake_now(), 0))


async def restart():
    boot = (await ha())["info"]["boot"]
    await ha(call="homeassistant.restart", wait=False)
    info = await wait_ready(boot)
    CLOCK["offset"] = info["time"] - time.time()  # the clock it started on
    await asyncio.sleep(5)  # the start trigger's run


def routine(name, **inputs):
    base = {"routine_name": name, "todo_list": LIST, "phones": [PHONES["Pixel"]]}
    return {"id": name, "alias": name, "use_blueprint": {"path": "mtx26/daily_routine.yaml", "input": {**base, **inputs}}}


async def install(*automations):
    """Replaces every automation; a reload also schedules the triggers on the moved clock."""
    with open("/config/automations.yaml", "w") as f:
        json.dump(list(automations), f, indent=1)  # JSON is YAML
    await ha(call="automation.reload")


async def items():
    resp = await ha(call="todo.get_items", data={"entity_id": LIST, "status": ["needs_action", "completed"]})
    return {i["summary"]: i for i in resp["response"][LIST]["items"]}


async def add_item(name, status="needs_action"):
    await ha(call="todo.add_item", data={"entity_id": LIST, "item": name})
    if status != "needs_action":
        await ha(call="todo.update_item", data={"entity_id": LIST, "item": name, "status": status})


async def status(name):
    item = (await items()).get(name)
    return item["status"] if item else None


async def last_triggered(name):
    st = (await ha(get=f"automation.{name.lower().replace(' ', '_')}"))["state"]
    value = st and st["attributes"].get("last_triggered")
    return dt.datetime.fromisoformat(value).timestamp() if value else None


def tagged(name):
    tag = "routine_" + name.lower().replace(" ", "_")
    return [p for p in PUSHES if p["data"].get("tag") == tag]


def pushes(name):
    return [p for p in tagged(name) if p["message"] != "clear_notification"]


def withdrawn(name):
    return sorted(p["phone"] for p in tagged(name) if p["message"] == "clear_notification")


def check(scenario, ok, detail):
    ROWS.append({"scenario": scenario, "ok": bool(ok), "detail": detail})
    print(f"{'PASS' if ok else 'FAIL'}  {scenario}: {detail}", flush=True)


# ---------------------------------------------------------------- scenarios
MON, TUE, WED = "2026-12-21", "2026-12-22", "2026-12-23"


async def fixed_time():
    """Several routines share one reminder time; only some may ring."""
    await set_clock(at(MON, "08:00:00"))
    await ha(state={"entity": "device_tracker.alice", "state": "not_home"})
    await ha(state={"entity": "device_tracker.bob", "state": "home"})
    await add_item("Ticked", "completed")
    r = "08:00:10"
    await install(
        routine("Brush teeth", reminder_time=r, phones=[PHONES["Pixel"], PHONES["iPhone"]]),
        routine("Weekday", reminder_time=r, weekdays=["tue", "wed", "thu", "fri", "sat", "sun"]),
        routine("End time", reminder_time=r, end_time="08:00:05"),
        routine("Away", reminder_time=r, person="person.alice"),
        routine("Home", reminder_time=r, person="person.bob", notification_title="Hi",
                notification_message="Go now", done_label="OK", notification_group="morning"),
        routine("Ticked", reminder_time=r),
        routine("Paused", reminder_time=r, extra_conditions=[
            {"condition": "state", "entity_id": "device_tracker.bob", "state": "not_home"}]),
        routine("Allowed", reminder_time=r, extra_conditions=[
            {"condition": "state", "entity_id": "device_tracker.bob", "state": "home"}]),
    )
    await sleep_until(at(MON, r), 6)
    got = pushes("Brush teeth")
    expected = {"title": "Brush teeth", "message": "It's time.", "data": {
        "tag": "routine_brush_teeth", "group": "routine",
        "actions": [{"action": f"ROUTINE_DONE_brush_teeth_{MON}", "title": "Done"}]}}
    check("fixed time", sorted(p["phone"] for p in got) == ["Pixel", "iPhone"]
          and all({k: p[k] for k in ("title", "message")} == {k: expected[k] for k in ("title", "message")}
                  and p["data"] == expected["data"] for p in got)
          and all(p["t"] >= at(MON, r).timestamp() for p in got),
          f"one push per phone at {r}, standard payload: {got}")
    check("item created", await status("Brush teeth") == "needs_action", "missing item added, to do")
    home = pushes("Home")
    check("texts from the form", len(home) == 1 and home[0]["title"] == "Hi" and home[0]["message"] == "Go now"
          and home[0]["data"]["group"] == "morning" and home[0]["data"]["actions"][0]["title"] == "OK", f"{home}")
    check("extra condition true", len(pushes("Allowed")) == 1, f"{pushes('Allowed')}")
    for name, why in [("Weekday", "weekday filter"), ("End time", "end time"),
                      ("Away", "presence off"), ("Ticked", "already done"),
                      ("Paused", "extra condition false")]:
        ran = (await last_triggered(name) or 0) >= at(MON, r).timestamp()
        check(why, ran and not pushes(name), f"{name}: ran at {r}, no push")


async def wake_up():
    """30 min after a wake-up sensor; the fixed time is ignored in this mode."""
    await set_clock(at(MON, "08:10:50"))
    wake = at(MON, "07:40:58").astimezone(dt.UTC).isoformat()
    await ha(state={"entity": "sensor.wake_up", "state": wake, "attributes": {"device_class": "timestamp"}})
    await install(routine("Stretch", reminder_mode="wake", wake_sensor="sensor.wake_up", wake_delay=30,
                          reminder_time="08:10:55"))
    await sleep_until(at(MON, "08:10:57"))
    early = pushes("Stretch")
    await sleep_until(at(MON, "08:11:00"), 6)
    got = pushes("Stretch")
    check("wake-up + N", not early and len(got) == 1 and got[0]["t"] >= at(MON, "08:11:00").timestamp(),
          f"nothing at the fixed time 08:10:55, one push at the minute after 08:10:58: {got}")


async def midnight_and_done():
    await set_clock(at(MON, "23:59:50"))
    await add_item("Floss", "completed")
    await install(routine("Floss", reminder_time="21:00:00"))
    await sleep_until(at(TUE, "00:00:00"), 4)
    check("midnight reset", await status("Floss") == "needs_action", "completed item back to to do at 00:00")
    for action, expected, why in [
        (f"ROUTINE_DONE_floss_{MON}", "needs_action", "Done of another date ticks nothing"),
        (f"ROUTINE_DONE_floss_teeth_{TUE}", "needs_action", "Done of another routine ticks nothing"),
        (f"ROUTINE_DONE_floss_{TUE}", "completed", "Done of today ticks the item"),
    ]:
        await ha(event="mobile_app_notification_action", data={"action": action})
        await asyncio.sleep(2)
        check("done action", await status("Floss") == expected, f"{action}: {why}")


async def ticked():
    """Two routines of one list, reminded on two phones."""
    await set_clock(at(TUE, "07:00:00"))
    both, r = [PHONES["Pixel"], PHONES["iPhone"]], "07:00:10"
    await install(routine("Teeth", reminder_time=r, phones=both), routine("Pill", reminder_time=r, phones=both))
    await sleep_until(at(TUE, r), 4)
    await ha(event="mobile_app_notification_action", data={"action": f"ROUTINE_DONE_teeth_{TUE}"})
    await asyncio.sleep(3)
    check("ticked", len(pushes("Teeth")) == len(pushes("Pill")) == 2 and withdrawn("Teeth") == ["Pixel", "iPhone"]
          and not withdrawn("Pill"), f"Done on one phone: withdrawn from both, the other routine stays: {withdrawn('Teeth')}")
    await ha(call="todo.remove_item", data={"entity_id": LIST, "item": "Pill"})
    await asyncio.sleep(3)
    check("ticked", await status("Pill") is None and not withdrawn("Pill"), "item deleted: not created again, nothing withdrawn")
    await add_item("Pill")
    await asyncio.sleep(1)
    await ha(call="todo.update_item", data={"entity_id": LIST, "item": "Pill", "status": "completed"})
    await asyncio.sleep(3)
    check("ticked", withdrawn("Pill") == ["Pixel", "iPhone"], f"ticked in the list: withdrawn from both: {withdrawn('Pill')}")


async def restart_catch_up():
    await set_clock(at(TUE, "08:00:00"))
    await install(
        routine("Vitamins", reminder_time="08:00:10"),
        routine("Water", reminder_time="08:01:00"),
        routine("Plants", reminder_time="08:02:00", end_time="08:03:00"),
    )
    await sleep_until(at(TUE, "08:00:10"), 4)
    before = len(pushes("Vitamins"))
    await set_clock(at(TUE, "08:05:00"), now=False)
    await restart()
    check("restart catch-up", before == 1 and len(pushes("Vitamins")) == 1 and len(pushes("Water")) == 1
          and not pushes("Plants"),
          "reminded before the stop: not again; missed while stopped: once; past the end time: never")
    await restart()
    check("restart catch-up", len(pushes("Water")) == 1 and len(pushes("Vitamins")) == 1,
          "a second restart sends nothing more")


async def missed_midnight():
    await set_clock(at(TUE, "23:59:00"))
    await add_item("Night pill", "completed")
    await install(routine("Night pill", reminder_time="23:59:05"))
    await sleep_until(at(TUE, "23:59:05"), 2)
    await set_clock(at(WED, "00:00:30"), now=False)
    await restart()
    check("missed midnight", await status("Night pill") == "needs_action" and not pushes("Night pill"),
          "stopped over midnight: reset at the start, no reminder")


async def main():
    app = web.Application()
    app.router.add_post("/push", push)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8080).start()
    PHONES.update((await wait_ready())["phones"])
    for scenario in (fixed_time, wake_up, midnight_and_done, ticked, restart_catch_up, missed_midnight):
        try:
            await scenario()
        except Exception as err:  # one broken scenario must not hide the others
            check(scenario.__name__, False, f"{type(err).__name__}: {err}")
    with open(f"{OUT}/rows.json", "w") as f:
        json.dump(ROWS, f, indent=1)
    with open(f"{OUT}/pushes.json", "w") as f:
        json.dump(PUSHES, f, indent=1)
    failed = [r for r in ROWS if not r["ok"]]
    print(f"{len(ROWS) - len(failed)}/{len(ROWS)} checks passed")
    return 1 if failed or not ROWS else 0


sys.exit(asyncio.run(main()))
