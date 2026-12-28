#!/usr/bin/env bash
# Replays the BP1 scenarios in a disposable Home Assistant with Mosquitto and two
# simulated Frigate 0.18.4 APIs, on an internal Docker network with no published port.
# Usage: tests/run.sh [contract,api,scope,consumer,reload,activity,outage]   (needs Docker; downloads two pinned files once)
#        tests/run.sh not:scope,contract   every group but these
#        tests/run.sh real   same environment with a disposable Frigate 0.18.4 instead of the simulations
# BP1_OUT: output directory (default: a new temporary one) for mqtt-trace.txt, the trace of the test broker.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
HA_IMAGE=${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2}
MQTT_IMAGE=${MQTT_IMAGE:-eclipse-mosquitto:2.1.2@sha256:6f8d8a947c506f8a2290ec65cd4bd2bc7cb4d43fb5f6271f861cb013e2ef9797}
FRIGATE_IMAGE=${FRIGATE_IMAGE:-ghcr.io/blakeblackshear/frigate:0.18.4}
CACHE=${BP1_CACHE:-$ROOT/tests/.cache}
FRIGATE_HASS_URL=https://github.com/blakeblackshear/frigate-hass-integration/archive/refs/tags/v5.16.0.tar.gz
FRIGATE_HASS_SHA=c05f4b0d360746329339c50be1517bf3bf2bd9590dc1cab182183fd4a5ca2aa6
PROXY_LIB=hass_web_proxy_lib-0.0.8-py3-none-any.whl
PROXY_LIB_URL=https://files.pythonhosted.org/packages/py3/h/hass-web-proxy-lib/$PROXY_LIB
PROXY_LIB_SHA=2e26d944f80a0f1459eb4c8ff15e0e5d84daa5775b71fa9885769427d2392706

fetch() { # url sha256 file
  [ -f "$CACHE/$3" ] || curl -sSfL -o "$CACHE/$3.part" "$1"
  [ -f "$CACHE/$3" ] || mv "$CACHE/$3.part" "$CACHE/$3"
  echo "$2  $CACHE/$3" | sha256sum -c --quiet || { rm -f "$CACHE/$3"; echo "bad checksum: $3" >&2; exit 1; }
}
mkdir -p "$CACHE"
fetch "$FRIGATE_HASS_URL" "$FRIGATE_HASS_SHA" frigate-hass-integration-5.16.0.tar.gz
fetch "$PROXY_LIB_URL" "$PROXY_LIB_SHA" "$PROXY_LIB"

RUN=${BP1_RUN:-bp1-test-$$}
WORK=$(mktemp -d "${TMPDIR:-/tmp}/bp1-test.XXXXXX")
OUT=${BP1_OUT:-$(mktemp -d "${TMPDIR:-/tmp}/bp1-out.XXXXXX")}
mkdir -p "$OUT"
rm -f "$OUT/mqtt-trace.txt"
cleanup() {
  docker rm -f "$RUN-ha" "$RUN-mqtt" "$RUN-frigate" >/dev/null 2>&1 || true
  docker network rm "$RUN" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT INT TERM

# Home Assistant configuration: fixture, Frigate integration, blueprint and the example package.
cp -r "$ROOT/tests/ha/config" "$WORK/config"
mkdir -p "$WORK/config/custom_components" "$WORK/config/blueprints/automation/mtx26" "$WORK/config/packages" "$WORK/deps"
cp -r "$ROOT/tests/ha/custom_components/bp1_test" "$WORK/config/custom_components/"
cp -r "$ROOT/tests/fixtures/frigate-0.18.4" "$WORK/config/custom_components/bp1_test/fixtures"
tar -xzf "$CACHE/frigate-hass-integration-5.16.0.tar.gz" -C "$WORK" frigate-hass-integration-5.16.0/custom_components/frigate
mv "$WORK/frigate-hass-integration-5.16.0/custom_components/frigate" "$WORK/config/custom_components/"
cp "$CACHE/$PROXY_LIB" "$WORK/deps/"
cp "$ROOT/blueprints/automation/frigate_false_positive_filter.yaml" "$WORK/config/blueprints/automation/mtx26/"
# The tested package is the documented example, only pointed at the two simulated instances.
if [ "${1:-}" = real ]; then
  sed 's#http://frigate.example:5000#http://frigate:5000#' "$ROOT/examples/packages/frigate_api.yaml" > "$WORK/config/packages/frigate_api.yaml"
  printf 'bp1_test:\n  frigate_url: http://frigate:5000\n' >> "$WORK/config/configuration.yaml"
else
  sed 's#http://frigate.example:5000#http://127.0.0.1:5000#' "$ROOT/examples/packages/frigate_api.yaml" > "$WORK/config/packages/frigate_api.yaml"
  sed -e 's#http://frigate.example:5000#http://127.0.0.1:5001#' -e 's#frigate_api_#frigate2_api_#' \
    "$ROOT/examples/packages/frigate_api.yaml" > "$WORK/config/packages/frigate2_api.yaml"
fi
printf 'listener 1883\nallow_anonymous true\npersistence false\n' > "$WORK/mosquitto.conf"

docker network create --internal "$RUN" >/dev/null
if [ "${1:-}" = real ]; then
  # No bind mount: Frigate writes as root, its files go away with the container.
  docker create --name "$RUN-frigate" --network "$RUN" --network-alias frigate --memory 2g --shm-size 256m \
    --tmpfs /tmp/cache "$FRIGATE_IMAGE" >/dev/null
  docker cp "$ROOT/tests/frigate/." "$RUN-frigate:/config"
  docker start "$RUN-frigate" >/dev/null
fi
docker run -d --name "$RUN-mqtt" --network "$RUN" --network-alias mqtt --memory 128m \
  -v "$WORK/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro" "$MQTT_IMAGE" >/dev/null
docker run -d --name "$RUN-ha" --network "$RUN" --memory 2g --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e TZ=UTC -e PYTHONPATH="/deps/$PROXY_LIB" \
  -v "$WORK/config:/config" -v "$WORK/deps:/deps:ro" -v "$ROOT/tests:/tests:ro" -v "$OUT:/out" \
  --entrypoint python "$HA_IMAGE" -m homeassistant -c /config --skip-pip >/dev/null

scenarios() { docker exec "$RUN-ha" python /tests/scenarios.py "$@"; }
status=0
if [ "${1:-}" = real ]; then
  scenarios real || status=1
else
  scenarios main "${1:-}" || status=1
fi
groups=${1:-}
case ",${groups#not:}," in *,outage,*) named=1 ;; *) named=0 ;; esac
case $groups in "") outage=1 ;; real) outage=0 ;; not:*) outage=$((1 - named)) ;; *) outage=$named ;; esac
if [ "$outage" = 1 ]; then
  # MQTT outage while a write is being verified: the broker stops, then comes back.
  scenarios outage-start || status=1
  docker stop -t 0 "$RUN-mqtt" >/dev/null
  sleep 6
  docker start "$RUN-mqtt" >/dev/null
  scenarios outage-check || status=1
fi
echo "Trace of the test broker: $OUT/mqtt-trace.txt ($(wc -l < "$OUT/mqtt-trace.txt" 2>/dev/null || echo 0) messages)"
if [ "$status" -ne 0 ]; then
  echo "--- Home Assistant log (tail)"; docker logs --tail 60 "$RUN-ha" 2>&1 | grep -v DEBUG || true
fi
exit "$status"
