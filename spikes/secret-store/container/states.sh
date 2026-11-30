#!/usr/bin/env bash
# Observes GNOME Keyring states for #160 in a disposable, unprivileged container.
# Usage: bash spikes/secret-store/container/states.sh > result.jsonl
set -euo pipefail
root="$(cd "$(dirname "$0")/../../.." && pwd)"
base="$(sed -n 's/^  \[arch\]="\([^"]*\)"$/\1/p' "$root/scripts/docker-tests.sh")"
[[ -n "$base" ]] || { echo 'Cannot resolve the stage-2 Arch base.' >&2; exit 2; }
docker build --quiet --tag ayvu-research:keyring --build-arg "BASE=$base" \
  --file "$root/spikes/secret-store/container/Dockerfile" "$root/spikes/secret-store" >&2
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  ayvu-research:keyring bash /home/research/spike/container/inside.sh
