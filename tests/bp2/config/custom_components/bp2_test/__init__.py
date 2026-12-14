"""BP2 test harness: fake Companion phones and an MQTT command channel.

Phones are real mobile_app entries whose push URL is the mock server of the
internal test network: notifications go through Home Assistant's mobile_app
code and stop at the mock, never at a push service. Commands on bp2test/cmd
set states, reload the automations or fire events; the store sensor is
mirrored on bp2test/store and the registry ids on bp2test/info.
"""
import asyncio
import json
import secrets

from homeassistant.components import mqtt
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_state_change_event

DOMAIN = "bp2_test"
STORE = "sensor.frigate_smart_notifications"


async def async_setup(hass, config):
    conf = config.get(DOMAIN) or {}
    push_url = conf["push_url"]

    async def register_phones():
        present = {e.data["device_name"] for e in hass.config_entries.async_entries("mobile_app")}
        for phone in conf["phones"]:
            if phone["name"] in present:
                continue
            apple = phone["os"] == "iOS"
            await hass.config_entries.flow.async_init("mobile_app", context={"source": "registration"}, data={
                # Without push data mobile_app registers no notify action for the phone.
                "app_data": {"push_token": f"token-{phone['name']}", "push_url": push_url}
                if phone.get("push", True) else {},
                "app_id": "io.robbie.HomeAssistant" if apple else "io.homeassistant.companion.android",
                "app_name": "Home Assistant", "app_version": "2026.12", "device_name": phone["name"],
                "manufacturer": "Apple" if apple else "Google", "model": "test", "os_name": phone["os"],
                "os_version": "18" if apple else "15", "supports_encryption": False,
                "device_id": f"bp2-{phone['name']}", "user_id": "bp2-test-user",
                "webhook_id": secrets.token_hex(32), "secret": None, "cloudhook_url": None,
                "remote_ui_url": None})

    async def publish_info():
        devices = dr.async_get(hass)
        info = {
            "frigate": {e.data["client_id"]: e.entry_id for e in hass.config_entries.async_entries("frigate")},
            "phones": {d.name: d.id for e in hass.config_entries.async_entries("mobile_app")
                       for d in dr.async_entries_for_config_entry(devices, e.entry_id)},
            "services": sorted(hass.services.async_services_for_domain("notify")),
            "automations": {st.attributes.get("id"): st.state for st in hass.states.async_all("automation")},
        }
        await mqtt.async_publish(hass, "bp2test/info", json.dumps(info), retain=True)

    async def run_command(cmd):
        if "state" in cmd:
            s = cmd["state"]
            hass.states.async_set(s["entity"], s["state"], s.get("attributes"))
        if "remove" in cmd:
            hass.states.async_remove(cmd["remove"])
        if "event" in cmd:
            hass.bus.async_fire(cmd["event"], cmd.get("data") or {})
        if "call" in cmd:
            domain, service = cmd["call"].split(".")
            await hass.services.async_call(domain, service, cmd.get("data") or {}, blocking=True)
        if cmd.get("info"):
            await publish_info()
        await mqtt.async_publish(hass, "bp2test/ack", json.dumps({"id": cmd.get("id")}))

    @callback
    def command(message):
        hass.async_create_task(run_command(json.loads(message.payload)))

    @callback
    def mirror_later(_event):
        hass.async_create_task(mirror())

    async def mirror():
        state = hass.states.get(STORE)
        store = state.attributes.get("store") if state else None
        await mqtt.async_publish(hass, "bp2test/store", json.dumps(store, default=str), retain=True)

    async def started(_event):
        await mqtt.async_wait_for_mqtt_client(hass)
        await register_phones()
        await asyncio.sleep(1)
        await mqtt.async_subscribe(hass, "bp2test/cmd", command)
        await asyncio.sleep(3)  # Home Assistant subscribes to the broker in batches, a little later
        async_track_state_change_event(hass, [STORE], mirror_later)
        await mirror()
        await publish_info()
        await mqtt.async_publish(hass, "bp2test/ready", "on", retain=True)

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, started)
    return True
