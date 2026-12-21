#!/usr/bin/env bash
# Replays the daily routine scenarios in a real Home Assistant on a movable
# clock (tests/routine/clock.py), with fake Companion phones whose pushes stop
# at the runner (tests/routine/runner.py), on an internal Docker network: no
# Internet, no published port, no real phone. Two containers, removed on exit
# with the network.
# Usage: tests/run_routine.sh [output dir]
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$(mktemp -d "${TMPDIR:-/tmp}/routine-out.XXXXXX")}
HA_IMAGE=${HA_IMAGE:-ghcr.io/home-assistant/home-assistant:2026.12.2}
P=${ROUTINE_RUN:-routine-$$}
mkdir -p "$OUT"

WORK=$(mktemp -d "${TMPDIR:-/tmp}/routine-work.XXXXXX")
cleanup() {
  docker logs "$P-ha" > "$OUT/home-assistant.log" 2>&1 || true
  docker rm -f "$P-ha" "$P-mock" >/dev/null 2>&1 || true
  docker network rm "$P" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

C=$WORK/config
cp -R "$REPO/tests/routine/config" "$C"
mkdir -p "$C/blueprints/automation/mtx26"
# BLUEPRINT: another version to replay (a red run before a fix).
cp "${BLUEPRINT:-$REPO/blueprints/automation/daily_routine.yaml}" "$C/blueprints/automation/mtx26/daily_routine.yaml"

docker network create --internal "$P" >/dev/null
docker run -d --name "$P-mock" --network "$P" --network-alias routine-mock --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 -v "$REPO/tests:/tests:ro" -v "$C:/config" -v "$OUT:/out" \
  --entrypoint python "$HA_IMAGE" -u /tests/routine/runner.py /out >/dev/null
# Restarted by Docker when Home Assistant restarts itself (exit code 100).
docker run -d --name "$P-ha" --network "$P" --network-alias routine-ha --restart on-failure:10 \
  --user "$(id -u):$(id -g)" -e HOME=/tmp -e TZ=Europe/Paris -v "$REPO/tests:/tests:ro" -v "$C:/config" \
  --entrypoint python "$HA_IMAGE" /tests/routine/clock.py -c /config --skip-pip >/dev/null

echo "### Daily routine scenarios (moved clock)"
docker logs -f "$P-mock" &
code=$(docker wait "$P-mock")
wait || true
echo "### Home Assistant errors"
docker logs "$P-ha" 2>&1 | grep -E "ERROR|Error rendering|Invalid|Traceback" || echo "none"
echo "Results in $OUT (rows.json, pushes.json, home-assistant.log)"
exit "$code"
