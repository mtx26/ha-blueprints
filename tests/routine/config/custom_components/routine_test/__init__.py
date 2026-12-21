"""Daily routine test harness: fake Companion phones, a movable clock, commands.

Phones are real mobile_app entries whose push URL is the mock server of the
internal test network: notifications go through Home Assistant's mobile_app
code and stop at the mock. POST /api/routine_test (no auth, internal network
only) sets states, fires events, calls actions, moves the clock set up by
tests/routine/clock.py and answers with the result.
"""
import json
import secrets
import time

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import SupportsResponse
from homeassistant.helpers import device_registry as dr

import routine_clock

DOMAIN = "routine_test"
BOOT = secrets.token_hex(4)  # changes on every start: the runner sees a restart


async def async_setup(hass, config):
    conf = config[DOMAIN]
    ready = {"on": False}

    async def register_phones():
        present = {e.data["device_name"] for e in hass.config_entries.async_entries("mobile_app")}
        for name in conf["phones"]:
            if name in present:
                continue
            await hass.config_entries.flow.async_init("mobile_app", context={"source": "registration"}, data={
                "app_data": {"push_token": f"token-{name}", "push_url": conf["push_url"]},
                "app_id": "io.homeassistant.companion.android", "app_name": "Home Assistant",
                "app_version": "2026.12", "device_name": name, "manufacturer": "Google", "model": "test",
                "os_name": "Android", "os_version": "15", "supports_encryption": False,
                "device_id": f"routine-{name}", "user_id": "routine-test-user",
                "webhook_id": secrets.token_hex(32), "secret": None, "cloudhook_url": None,
                "remote_ui_url": None})

    async def started(_event):
        await register_phones()
        ready["on"] = True

    def info():
        devices = dr.async_get(hass)
        return {
            "ready": ready["on"], "boot": BOOT, "time": time.time(),
            "phones": {d.name: d.id for e in hass.config_entries.async_entries("mobile_app")
                       for d in dr.async_entries_for_config_entry(devices, e.entry_id)},
            "services": sorted(hass.services.async_services_for_domain("notify")),
        }

    class Command(HomeAssistantView):
        url = "/api/routine_test"
        name = "api:routine_test"
        requires_auth = False

        async def post(self, request):
            cmd = await request.json()
            out = {}
            if "clock" in cmd:
                # The next start reads the file; "now" moves this run's clock too.
                offset = cmd["clock"] - routine_clock.real_time()
                await hass.async_add_executor_job(routine_clock.save, offset)
                if cmd.get("now", True):
                    routine_clock.offset = offset
            if "state" in cmd:
                s = cmd["state"]
                hass.states.async_set(s["entity"], s["state"], s.get("attributes"))
            if "event" in cmd:
                hass.bus.async_fire(cmd["event"], cmd.get("data") or {})
            if "call" in cmd:
                domain, service = cmd["call"].split(".")
                if cmd.get("wait", True):
                    out["response"] = await hass.services.async_call(
                        domain, service, cmd.get("data") or {}, blocking=True,
                        return_response=hass.services.supports_response(domain, service) == SupportsResponse.ONLY)
                else:
                    hass.async_create_task(hass.services.async_call(domain, service, cmd.get("data") or {}))
            if "get" in cmd:
                st = hass.states.get(cmd["get"])
                out["state"] = st.as_dict() if st else None
            out["info"] = info()
            return web.json_response(out, dumps=lambda o: json.dumps(o, default=str))

    hass.http.register_view(Command)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started)
    return True
