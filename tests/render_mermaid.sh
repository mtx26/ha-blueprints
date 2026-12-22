#!/bin/sh
# Renders every Mermaid block of docs/ with a pinned mermaid-cli: fails if one
# does not parse, as GitHub would then show an error instead of the diagram.
set -eu
image=minlag/mermaid-cli:11.4.2@sha256:99c983b3ab4e14033f2880bc1b9de17e5090b4515dabd63fe9cf8c0ae6130956
root=$(cd "$(dirname "$0")/.." && pwd)
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
for f in $(find "$root/docs" -name '*.md' | sort); do
  awk -v base="$out/$(basename "$f" .md)" \
    '/^```mermaid$/ { n++; on = 1; next } /^```$/ { on = 0 } on { print > (base "-" n ".mmd") }' "$f"
done
status=0
for m in "$out"/*.mmd; do
  [ -e "$m" ] || continue
  n=$(basename "$m")
  if docker run --rm --user "$(id -u):$(id -g)" -v "$out:/data" "$image" -q -i "/data/$n" -o "/data/$n.svg" > "$out/$n.log" 2>&1; then
    echo "ok   $n"
  else
    echo "FAIL $n"; sed -n 1,8p "$out/$n.log"; status=1
  fi
done
exit "$status"
