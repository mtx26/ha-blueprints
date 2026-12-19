#!/usr/bin/env bash
# Screenshots of the BP2 and BP1 forms in Home Assistant's frontend (desktop, phone), on
# an internal Docker network. Usage: tests/bp2/ui_form.sh <playwright-core dir> [out]
set -euo pipefail
REPO=$(cd "$(dirname "$0")/../.." && pwd)
PW=$1
OUT=${2:-$(mktemp -d "${TMPDIR:-/tmp}/bp2-ui.XXXXXX")}
HA_IMAGE=${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2}
MQTT_IMAGE=${MQTT_IMAGE:-eclipse-mosquitto:2.1.2@sha256:6f8d8a947c506f8a2290ec65cd4bd2bc7cb4d43fb5f6271f861cb013e2ef9797}
P=bp2-ui-$$
WORK=$(mktemp -d "${TMPDIR:-/tmp}/bp2-uiwork.XXXXXX")
cleanup() {
  docker rm -f "$P-ha" "$P-mqtt" "$P-pw" >/dev/null 2>&1 || true
  docker network rm "$P" >/dev/null 2>&1 || true
  cp "$WORK/config/automations.yaml" "$OUT/automations-after-ui.yaml" 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT
mkdir -p "$OUT"
C=$WORK/config
cp -r "$REPO/tests/bp2/config" "$C"
mkdir -p "$C/blueprints/automation/mtx26" "$C/packages"
cp "$REPO/blueprints/automation/frigate_smart_notifications.yaml" "$REPO/blueprints/automation/frigate_false_positive_filter.yaml" \
  "$C/blueprints/automation/mtx26/"
cp "$REPO/examples/packages/frigate_smart_notifications.yaml" "$C/packages/"
docker network create --internal "$P" >/dev/null
docker run -d --name "$P-mqtt" --network "$P" --network-alias bp2-mqtt \
  -v "$REPO/tests/bp2/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro" "$MQTT_IMAGE" >/dev/null
docker run -d --name "$P-ha" --network "$P" --network-alias bp2-ha --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$C:/config" --entrypoint python "$HA_IMAGE" -m homeassistant -c /config --skip-pip >/dev/null
docker exec "$P-mqtt" mosquitto_sub -t bp2test/ready -C 1 -W 180 >/dev/null
info=$(docker exec "$P-mqtt" mosquitto_sub -t bp2test/info -C 1 -W 10)
# The same two rules as the end-to-end run, with the registry ids of this instance,
# and a BP1 automation with only its instance set.
python3 - "$info" > "$C/automations.yaml" <<'PY'
import json, sys
info = json.loads(sys.argv[1]); ph = info["phones"]
print(json.dumps([{"id": "std", "alias": "BP2 standalone", "use_blueprint": {
    "path": "mtx26/frigate_smart_notifications.yaml", "input": {"frigate_instance": info["frigate"]["frigate_a"], "rules": [
        {"name": "Main", "devices": [ph["Pixel"], ph["iPhone"]], "cameras": ["camera.frigate_a_cam_a"], "objects": ["person"]},
        {"name": "Delay", "devices": [ph["Tablet"]], "cameras": ["camera.frigate_a_cam_c"], "cooldown": 10}]}}},
    {"id": "bp1", "alias": "BP1", "use_blueprint": {"path": "mtx26/frigate_false_positive_filter.yaml",
        "input": {"frigate_instance": info["frigate"]["frigate_a"]}}}], indent=1))
PY
docker exec "$P-mqtt" mosquitto_pub -t bp2test/cmd -m '{"call": "automation.reload", "id": 1}'
sleep 3
docker run --name "$P-pw" --network "$P" --user "$(id -u):$(id -g)" -e HOME=/tmp -e PLAYWRIGHT_CORE=/pw/index.mjs \
  -v "$PW:/pw:ro" -v "$REPO/tests/bp2/ui_form.mjs:/ui_form.mjs:ro" -v "$OUT:/out" \
  mcr.microsoft.com/playwright:v1.49.1-noble node /ui_form.mjs http://bp2-ha:8123 /out
echo "Screenshots in $OUT"
