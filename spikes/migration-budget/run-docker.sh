#!/usr/bin/env bash
# Sequential stage-2 Arch measurements. The caller identifies Docker's backing device.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
device="${1:?usage: run-docker.sh /dev/BACKING_DEVICE [measure.py arguments...]}"
shift
if [[ "$device" != /dev/* || ! -b "$device" ]]; then
  echo 'Expected the existing block device backing Docker storage.' >&2
  exit 2
fi
# Keep the image identical to scripts/docker-tests.sh arch:system.
base="$(sed -n 's/^  \[arch\]="\([^"]*\)"$/\1/p' scripts/docker-tests.sh)"
[[ -n "$base" ]] || { echo 'Cannot resolve the stage-2 Arch base.' >&2; exit 2; }
docker build --tag ayvu-test:arch --file docker/Dockerfile \
  --build-arg "BASE=$base" --build-arg FAMILY=pacman .
mkdir -p spikes/migration-budget/results
active_container=''
cleanup() {
  if [[ -n "$active_container" ]]; then
    docker rm -f "$active_container" >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

run_case() {
  local label="$1" rate="$2" cpu="$3"
  shift 3
  local container status=0
  local -a limits=() settings=()
  if (( rate > 0 )); then
    limits+=(--device-read-bps "$device:$rate" --device-write-bps "$device:$rate")
    settings+=(--read-bps "$rate" --write-bps "$rate")
  fi
  if [[ "$cpu" != none ]]; then
    limits+=(--cpus "$cpu")
    settings+=(--cpus "$cpu")
  fi
  # No bind mount for synthetic storage: /tmp remains on the container's overlayfs.
  container="$(docker create --interactive --network none "${limits[@]}" ayvu-test:arch \
    bash -euc '
      work=$(mktemp -d)
      cd "$work"
      tar -xf -
      export PYTHONPATH="$work/src" TMPDIR="$work"
      /home/ayvu/venvs/system/bin/python spikes/migration-budget/measure.py "$@"
    ' migration-budget "$@" --label "$label" --output-dir /tmp/migration-result "${settings[@]}")"
  active_container="$container"
  # Explicit source allowlist: no books, caches, results, notes or Git metadata.
  tar -cf - --null --files-from=<(git ls-files -z -- src/ayvu) \
    spikes/migration-budget/measure.py spikes/migration-budget/synthetic.py \
    spikes/migration-budget/timing.py \
    | docker start --attach --interactive "$container" >/dev/null && status=0 || status=$?
  docker cp "$container:/tmp/migration-result/measurement.json" \
    "spikes/migration-budget/results/$label.json" || status=1
  docker rm "$container" >/dev/null
  active_container=''
  return "$status"
}

# Nominal sequential bandwidth caps, experimental points rather than hardware claims.
run_case overlayfs 0 none "$@"
run_case hdd 52428800 none "$@"
run_case sd-card 5242880 none "$@"
run_case usb2 20971520 none "$@"
run_case cpu-starved 0 0.5 "$@"
