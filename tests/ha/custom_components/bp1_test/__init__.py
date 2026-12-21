"""Test fixture: two simulated Frigate 0.18.4 APIs and a control API for tests/scenarios.py.

Never install outside the disposable test environment: the control API calls any action.
"""

import asyncio
import copy
import json
import logging
import time
from pathlib import Path

from aiohttp import web

from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_LOGBOOK_ENTRY
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

DOMAIN = "bp1_test"
FIXTURES = Path(__file__).parent / "fixtures"
MQTT_HOST = "mqtt"
# Instance 2 reuses camera names of instance 1 on purpose (homonymous cameras).
INSTANCES = {
    5000: {"prefix": "frigate", "cameras": ["front", "garden", "yard"]},
    5001: {"prefix": "frigate2", "cameras": ["front", "garden"]},
}
CONTROL_PORT = 5099
_LOGGER = logging.getLogger(__name__)


class Records(logging.Handler):
    """Keeps the blueprint log lines and every warning or error."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("blueprints.") or record.levelno >= logging.WARNING:
            self.lines.append(
                {"logger": record.name, "level": record.levelname, "message": record.getMessage()}
            )


class FrigateSim:
    """The Frigate API routes BP1 and the Frigate integration use, with fault knobs."""

    def __init__(self, fixtures: dict, prefix: str, cameras: list[str]) -> None:
        config = copy.deepcopy(fixtures["config"])
        template = config["cameras"]["front"]
        config["cameras"] = {}
        config["mqtt"].update(topic_prefix=prefix, client_id=prefix, host=MQTT_HOST)
        self.config = config
        self.template = template
        self.stats = copy.deepcopy(fixtures["stats"])
        self.camera_stats = self.stats["cameras"]["front"]
        self.stats["cameras"] = {}
        for name in cameras:
            self.add_camera(name)
        self.reset({})

    def add_camera(self, name: str) -> None:
        # The integration shows a camera as unavailable while its camera_fps is 0.
        self.config["cameras"][name] = dict(copy.deepcopy(self.template), name=name)
        self.stats["cameras"][name] = dict(self.camera_stats, camera_fps=5.0)

    def reset(self, knobs: dict) -> None:
        self.events: dict[str, dict] = {}
        self.reviews: dict[str, dict] = {}
        self.pending: dict[str, list] = {}
        self.log: list[dict] = []
        self.knobs = {"get_status": 200, "post_status": 200,
                      "visible_after_reads": 0, "replace_description_after_post": None,
                      # Write applied, but the answer is lost: an error status, or a delay past the client timeout.
                      "status_after_apply": 200, "delay_after_apply": 0}
        self.knobs.update(knobs)
        self.cache: dict[str, tuple] = {}

    def cached(self, request: web.Request, answer) -> web.Response:
        """Frigate's nginx keeps JSON 200 answers 5 s unless X-Cache-Bypass is sent."""
        bypass = request.headers.get("X-Cache-Bypass", "") not in ("", "0")
        hit = self.cache.get(request.path)
        if not bypass and hit and time.monotonic() - hit[0] < 5:
            return web.json_response(hit[1])
        status, body = answer()
        if status == 200:
            self.cache[request.path] = (time.monotonic(), body)
        return web.json_response(body, status=status)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/api/version", lambda r: web.Response(text="0.18.4-e078001"))
        app.router.add_get("/api/stats", lambda r: web.json_response(self.stats))
        app.router.add_get("/api/config", lambda r: web.json_response(self.config))
        app.router.add_get("/api/events/{id}", self.get_event)
        app.router.add_post("/api/events/{id}/sub_label", self.post_sub_label)
        app.router.add_get("/api/review/event/{id}", self.get_review)
        app.router.add_post("/_sim/reset", self.c_reset)
        app.router.add_post("/_sim/event", self.c_event)
        app.router.add_post("/_sim/review", self.c_review)
        app.router.add_post("/_sim/knobs", self.c_knobs)
        app.router.add_post("/_sim/camera", self.c_camera)
        app.router.add_get("/_sim/log", lambda r: web.json_response(self.log))
        app.router.add_get("/_sim/raw/{id}", self.c_raw)
        return app

    # Frigate routes, answering like Frigate 0.18.4 (tests/fixtures/frigate-0.18.4).
    async def get_event(self, request: web.Request) -> web.Response:
        event_id = request.match_info["id"]
        self.log.append({"method": "GET", "path": request.path, "bypass": "X-Cache-Bypass" in request.headers})

        def answer():
            if self.knobs["get_status"] != 200:
                return self.knobs["get_status"], {"success": False}
            if event_id not in self.events:
                return 404, "Event not found"
            pending = self.pending.get(event_id)
            if pending:
                pending[1] -= 1
                if pending[1] < 0:
                    self.events[event_id]["sub_label"] = pending[0]
                    del self.pending[event_id]
            return 200, copy.deepcopy(self.events[event_id])
        return self.cached(request, answer)

    async def post_sub_label(self, request: web.Request) -> web.Response:
        event_id = request.match_info["id"]
        body = await request.json()
        self.log.append({"method": "POST", "path": request.path, "body": body})
        if self.knobs["post_status"] != 200:
            return web.json_response({"success": False, "message": "refused"}, status=self.knobs["post_status"])
        label = body.get("subLabel")
        if not isinstance(label, str) or len(label) > 100:
            return web.json_response({"detail": "invalid"}, status=422)
        if event_id not in self.events:
            return web.json_response({"success": False, "message": f"Event {event_id} not found."}, status=404)
        value = label or None
        if self.knobs["visible_after_reads"]:
            self.pending[event_id] = [value, self.knobs["visible_after_reads"]]
        else:
            self.events[event_id]["sub_label"] = value
        if self.knobs["replace_description_after_post"] is not None:
            self.events[event_id]["data"]["description"] = self.knobs["replace_description_after_post"]
            self.knobs["replace_description_after_post"] = None
        if self.knobs["delay_after_apply"]:
            await asyncio.sleep(self.knobs["delay_after_apply"])
        if self.knobs["status_after_apply"] != 200:
            return web.json_response({"success": False}, status=self.knobs["status_after_apply"])
        return web.json_response({"success": True, "message": f"Event {event_id} sub label set to {value}"})

    async def get_review(self, request: web.Request) -> web.Response:
        """Frigate's route, logged so that the scenarios see BP1 never calls it."""
        event_id = request.match_info["id"]
        self.log.append({"method": "GET", "path": request.path, "bypass": "X-Cache-Bypass" in request.headers})

        def answer():
            for review in self.reviews.values():
                if event_id in review["data"]["detections"]:
                    return 200, copy.deepcopy(review)
            return 404, {"success": False, "message": "Review item not found"}
        return self.cached(request, answer)

    # Control routes for the scenarios.
    async def c_reset(self, request: web.Request) -> web.Response:
        self.reset(await request.json())
        return web.json_response({})

    async def c_knobs(self, request: web.Request) -> web.Response:
        self.knobs.update(await request.json())
        return web.json_response(self.knobs)

    async def c_event(self, request: web.Request) -> web.Response:
        b = await request.json()
        event = self.events.get(b["id"]) or {
            "id": b["id"], "label": b.get("label", "person"), "sub_label": None, "camera": b["camera"],
            "start_time": 1797253881.0, "end_time": None, "false_positive": None, "zones": [],
            "thumbnail": None, "has_clip": True, "has_snapshot": True, "retain_indefinitely": False,
            "plus_id": None, "model_hash": None, "detector_type": None, "model_type": None,
            "data": {"type": "object", "score": 0.8, "top_score": 0.8},
        }
        for key in ("label", "sub_label", "camera", "end_time"):
            if key in b:
                event[key] = b[key]
        if "description" in b:
            event["data"]["description"] = b["description"]
        self.events[b["id"]] = event
        return web.json_response(event)

    async def c_review(self, request: web.Request) -> web.Response:
        b = await request.json()
        self.reviews[b["id"]] = {
            "id": b["id"], "camera": b["camera"], "start_time": 1797253880.0, "end_time": b.get("end_time"),
            "severity": "alert", "thumb_path": "/media/frigate/clips/review/thumb.webp",
            "data": {"detections": b["detections"], "objects": ["person"], "sub_labels": [], "zones": [], "audio": []},
        }
        return web.json_response(self.reviews[b["id"]])

    async def c_camera(self, request: web.Request) -> web.Response:
        self.add_camera((await request.json())["name"])
        return web.json_response({})

    async def c_raw(self, request: web.Request) -> web.Response:
        event = self.events.get(request.match_info["id"])
        return web.json_response(event, status=200 if event else 404)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    records = Records()
    logging.getLogger().addHandler(records)
    status = {"ready": False, "error": ""}
    # `bp1_test: {frigate_url: ...}` targets a real Frigate instead of the two simulations.
    urls = [config[DOMAIN]["frigate_url"]] if (config.get(DOMAIN) or {}).get("frigate_url") else [
        f"http://127.0.0.1:{port}" for port in INSTANCES]
    if len(urls) > 1:
        fixtures = await hass.async_add_executor_job(lambda: {
            name: json.loads((FIXTURES / f"api-{name}.json").read_text()) for name in ("config", "stats")})
        for port, spec in INSTANCES.items():
            runner = web.AppRunner(FrigateSim(fixtures, spec["prefix"], spec["cameras"]).app())
            await runner.setup()
            await web.TCPSite(runner, "127.0.0.1", port).start()
            hass.data.setdefault(DOMAIN, []).append(runner)

    async def call(request: web.Request) -> web.Response:
        b = await request.json()
        try:
            result = await hass.services.async_call(
                b["domain"], b["service"], b.get("data", {}), blocking=True,
                return_response=b.get("return_response", False),
            )
        except Exception as err:  # noqa: BLE001 - reported to the test driver
            return web.json_response({"error": f"{type(err).__name__}: {err}"}, status=500)
        return web.json_response({"result": result}, dumps=lambda o: json.dumps(o, default=str))

    async def states(request: web.Request) -> web.Response:
        prefix = request.query.get("prefix", "")
        return web.json_response([
            {"entity_id": s.entity_id, "state": s.state, "attributes": dict(s.attributes)}
            for s in hass.states.async_all() if s.entity_id.startswith(prefix)
        ], dumps=lambda o: json.dumps(o, default=str))

    async def entries(request: web.Request) -> web.Response:
        return web.json_response([
            {"entry_id": e.entry_id, "title": e.title, "state": e.state.value, "url": e.data.get("url")}
            for e in hass.config_entries.async_entries("frigate")
        ])

    async def entity(request: web.Request) -> web.Response:
        b = await request.json()
        changes = {k: b[k] for k in ("new_entity_id", "name") if k in b}
        er.async_get(hass).async_update_entity(b["entity_id"], **changes)
        return web.json_response({})

    async def log(request: web.Request) -> web.Response:
        lines = list(records.lines)
        if request.query.get("clear"):
            records.lines.clear()
        return web.json_response(lines)

    # What logbook.log fires, whoever calls it: the activity entries the blueprint writes.
    activity: list[dict] = []
    hass.bus.async_listen(EVENT_LOGBOOK_ENTRY, callback(lambda event: activity.append(dict(event.data))))

    async def logbook(request: web.Request) -> web.Response:
        entries = list(activity)
        if request.query.get("clear"):
            activity.clear()
        return web.json_response(entries)

    async def token(request: web.Request) -> web.Response:
        """An access token for Home Assistant's own REST API (logbook of one entity)."""
        user = await hass.auth.async_create_system_user("bp1 test", group_ids=[GROUP_ID_ADMIN])
        refresh = await hass.auth.async_create_refresh_token(user)
        return web.json_response({"token": hass.auth.async_create_access_token(refresh)})

    control = web.Application()
    control.router.add_get("/_ha/ready", lambda r: web.json_response(status))
    control.router.add_post("/_ha/call", call)
    control.router.add_get("/_ha/states", states)
    control.router.add_get("/_ha/entries", entries)
    control.router.add_post("/_ha/entity", entity)
    control.router.add_get("/_ha/log", log)
    control.router.add_get("/_ha/logbook", logbook)
    control.router.add_post("/_ha/token", token)
    runner = web.AppRunner(control)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", CONTROL_PORT).start()
    hass.data.setdefault(DOMAIN, []).append(runner)

    async def create_entries(_event=None) -> None:
        try:
            flows = hass.config_entries.flow
            if not hass.config_entries.async_entries("mqtt"):
                flow = await flows.async_init("mqtt", context={"source": "user"})
                await flows.async_configure(flow["flow_id"], {
                    "broker": MQTT_HOST, "port": 1883, "other_settings": {"set_client_cert": False, "set_ca_cert": "off", "transport": "tcp"}})
            # One after the other, so instance 1 gets camera.front and instance 2 camera.front_2.
            for url in urls:
                if not any(e.data.get("url") == url for e in hass.config_entries.async_entries("frigate")):
                    for _attempt in range(60):  # a real Frigate may still be starting
                        flow = await flows.async_init("frigate", context={"source": "user"})
                        result = await flows.async_configure(flow["flow_id"], {"url": url, "validate_ssl": False})
                        if result.get("errors") != {"base": "cannot_connect"}:
                            break
                        await asyncio.sleep(2)
                    if result.get("type") != "create_entry":
                        raise RuntimeError(f"frigate flow: {result.get('errors') or result.get('reason')}")
                    await hass.async_block_till_done()
            status["ready"] = True
        except Exception as err:  # noqa: BLE001 - surfaced through /_ha/ready
            _LOGGER.exception("bp1_test setup failed")
            status["error"] = f"{type(err).__name__}: {err}"

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, create_entries)
    return True
