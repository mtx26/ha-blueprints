#!/usr/bin/env bash
# Replays the Frigate Smart Notifications (BP2) tests, isolated:
#  1. decision table rendered by Home Assistant's template engine with a
#     controlled clock (tests/bp2/test_decide.py, no network);
#  2. end-to-end scenarios in a real Home Assistant with Mosquitto, a simulated
#     Frigate API and fake Companion phones (tests/bp2/runner.py), on an
#     internal Docker network: no Internet, no published port, no real phone.
# Three containers at most, removed on exit with the network and the volumes.
# Usage: tests/run_bp2.sh [unit|e2e|all] [output dir]
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
WHAT=${1:-all}
OUT=${2:-$(mktemp -d "${TMPDIR:-/tmp}/bp2-out.XXXXXX")}
HA_IMAGE=${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2}
MQTT_IMAGE=${MQTT_IMAGE:-eclipse-mosquitto:latest}
P=bp2-$$
mkdir -p "$OUT"

if [[ $WHAT == unit || $WHAT == all ]]; then
  echo "### Decision table (controlled clock)"
  docker run --rm --network none --user "$(id -u):$(id -g)" -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$REPO:/repo:ro" -v "$OUT:/out" --entrypoint python "$HA_IMAGE" /repo/tests/bp2/test_decide.py /out
fi
[[ $WHAT == unit ]] && exit 0

WORK=$(mktemp -d "${TMPDIR:-/tmp}/bp2-work.XXXXXX")
cleanup() {
  docker logs "$P-ha" > "$OUT/home-assistant.log" 2>&1 || true
  docker rm -f "$P-ha" "$P-mock" "$P-mqtt" >/dev/null 2>&1 || true
  docker network rm "$P" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

C=$WORK/config
cp -r "$REPO/tests/bp2/config" "$C"
mkdir -p "$C/blueprints/automation/mtx26" "$C/packages"
cp "$REPO/blueprints/automation/frigate_smart_notifications.yaml" "$C/blueprints/automation/mtx26/"
# The packages, pointed at the simulated Frigate API of each instance; the
# frigate_api_review command stands for the object filter blueprint's shared
# examples/packages/frigate_api.yaml (same name, URL and header).
sed 's#http://frigate.example:5000/api/#http://bp2-mock:8080/a/api/#' \
  "$REPO/examples/packages/frigate_smart_notifications.yaml" > "$C/packages/frigate_smart_notifications.yaml"
cat > "$C/packages/frigate_api.yaml" <<'YAML'
rest_command:
  frigate_api_review:
    url: "http://bp2-mock:8080/a/api/review/event/{{ event_id }}"
    method: get
    headers: {X-Cache-Bypass: "1"}
    timeout: 10
  frigate_b_api_review:
    url: "http://bp2-mock:8080/b/api/review/event/{{ event_id }}"
    method: get
    headers: {X-Cache-Bypass: "1"}
    timeout: 10
  frigate_b_api_review_id:
    url: "http://bp2-mock:8080/b/api/review/{{ review_id }}"
    method: get
    headers: {X-Cache-Bypass: "1"}
    timeout: 10
  frigate_b_api_events:
    url: "http://bp2-mock:8080/b/api/event_ids?ids={{ ids }}"
    method: get
    headers: {X-Cache-Bypass: "1"}
    timeout: 10
YAML

docker network create --internal "$P" >/dev/null
docker run -d --name "$P-mqtt" --network "$P" --network-alias bp2-mqtt \
  -v "$REPO/tests/bp2/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro" "$MQTT_IMAGE" >/dev/null
docker run -d --name "$P-mock" --network "$P" --network-alias bp2-mock --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 -v "$REPO/tests:/tests:ro" -v "$REPO/examples:/examples:ro" -v "$C:/config" -v "$OUT:/out" \
  --entrypoint python "$HA_IMAGE" -u /tests/bp2/runner.py /out >/dev/null
# Restarted by Docker when Home Assistant restarts itself (exit code 100).
docker run -d --name "$P-ha" --network "$P" --restart on-failure:3 --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e TZ=Europe/Paris -v "$C:/config" \
  --entrypoint python "$HA_IMAGE" -m homeassistant -c /config --skip-pip >/dev/null

echo "### End-to-end scenarios (real time)"
docker logs -f "$P-mock" &
code=$(docker wait "$P-mock")
wait || true
echo "### Home Assistant errors"
docker logs "$P-ha" 2>&1 | grep -E "ERROR|Error rendering|Invalid|Traceback" | grep -v "Error sending notification to Broken" || echo "none"
echo "Results in $OUT (rows.json, calls.json, pushes.json, payloads.json, home-assistant.log)"
exit "$code"
