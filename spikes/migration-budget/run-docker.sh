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
# Share the Docker stage's lock (#336): a test stage running beside a measurement skews both.
lock="${XDG_RUNTIME_DIR:-${TMPDIR:-/tmp}}/ayvu-docker-tests-$(id -u).lock"
exec 9>>"$lock"
if ! flock --nonblock 9; then
  echo 'A Docker stage or measurement is already running for this user.' >&2
  exit 3
fi
# Keep the image identical to scripts/docker-tests.sh arch:system.
base="$(sed -n 's/^  \[arch\]="\([^"]*\)"$/\1/p' scripts/docker-tests.sh)"
[[ -n "$base" ]] || { echo 'Cannot resolve the stage-2 Arch base.' >&2; exit 2; }
docker build --tag ayvu-test:arch --file docker/Dockerfile \
  --build-arg "BASE=$base" --build-arg FAMILY=pacman .
mkdir -p spikes/migration-budget/results
active_container=''
fixtures_parent="$(mktemp -d "${TMPDIR:-/tmp}/ayvu-migration-fixtures-XXXXXX")"
cleanup() {
  if [[ -n "$active_container" ]]; then
    docker rm -f "$active_container" >/dev/null 2>&1 || true
  fi
  rm -rf "$fixtures_parent"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Shows whether the caps reach the disk: cgroup limits can miss buffered writes on some filesystems.
calibrate() {
  local label="$1"
  shift
  docker run --rm --network none "$@" ayvu-test:arch bash -euc '
    cd "$(mktemp -d)"
    echo "sequential 32 MiB with fsync:"; dd if=/dev/zero of=seq bs=1M count=32 conv=fsync 2>&1 | tail -1
    echo "200 synchronous 4 KiB writes:"; dd if=/dev/zero of=sync bs=4k count=200 oflag=dsync 2>&1 | tail -1
    /home/ayvu/venvs/system/bin/python -c "if True:
      import os, random, time
      descriptor = os.open(\"seq\", os.O_RDONLY)
      os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_DONTNEED)
      os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_RANDOM)
      start = time.perf_counter()
      for page in random.Random(1).sample(range(8192), 300):
          os.pread(descriptor, 4096, page * 4096)
      print(f\"300 cold random 4 KiB reads: {time.perf_counter() - start:.2f} s\")"
  ' > "spikes/migration-budget/results/$label.calibration.txt" 2>&1
}

# Explicit source allowlist: no books, caches, results, notes or Git metadata.
sources() {
  tar -cf - --null --files-from=<(git ls-files -z -- src/ayvu) \
    spikes/migration-budget/measure.py spikes/migration-budget/synthetic.py \
    spikes/migration-budget/timing.py "$@"
}

# Generating history takes most of a run, and longer under a cap: build the synthetic fixtures
# once, unthrottled, and send the same files to every case.
prepare_fixtures() {
  sources | docker run --rm --interactive --network none ayvu-test:arch bash -euc '
      work=$(mktemp -d)
      cd "$work"
      tar -xf -
      export PYTHONPATH="$work/src" TMPDIR="$work"
      /home/ayvu/venvs/system/bin/python spikes/migration-budget/measure.py "$@" \
        --fixtures-only --fixture-cache "$work/fixtures" >&2
      tar -cf - fixtures
    ' migration-budget "$@" | tar -xf - -C "$fixtures_parent"
  [[ -d "$fixtures_parent/fixtures" ]]
}

# Appends one direction's caps to the caller's limits and settings. A cap of 0 means none.
add_caps() {
  local direction="$1" mib="$2" iops="$3"
  if (( mib > 0 )); then
    limits+=("--device-$direction-bps" "$device:$(( mib * 1048576 ))")
    settings+=("--$direction-bps" "$(( mib * 1048576 ))")
  fi
  if (( iops > 0 )); then
    limits+=("--device-$direction-iops" "$device:$iops")
    settings+=("--$direction-iops" "$iops")
  fi
}

# Arguments: label, read MiB/s, read IOPS, write MiB/s, write IOPS, CPUs (or none), measure.py's.
run_case() {
  local label="$1" cpu="$6"
  local container status=0
  local -a limits=() settings=()
  add_caps read "$2" "$3"
  add_caps write "$4" "$5"
  shift 6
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
      /home/ayvu/venvs/system/bin/python spikes/migration-budget/measure.py "$@" \
        --fixture-cache "$work/fixtures" --cold-cache
    ' migration-budget "$@" --label "$label" --output-dir /tmp/migration-result "${settings[@]}")"
  active_container="$container"
  calibrate "$label" "${limits[@]}"
  sources -C "$fixtures_parent" fixtures \
    | docker start --attach --interactive "$container" >/dev/null && status=0 || status=$?
  docker cp "$container:/tmp/migration-result/measurement.json" \
    "spikes/migration-budget/results/$label.json" || status=1
  docker rm "$container" >/dev/null
  active_container=''
  return "$status"
}

# Nominal caps, experimental points rather than hardware claims (see README.md). The block
# layer counts every request: SQLite reads a scan one page at a time with no drive cache to
# absorb it, and btrfs issues about seven requests per synchronous 4 KiB write. So the IOPS
# caps are set for the effective latency the calibration file shows, not the device's datasheet.
# A deadline on a slow disk is a result, not a reason to skip the other cases.
prepare_fixtures "$@"
failed=()
#        label           read MiB/s IOPS  write MiB/s IOPS  CPUs
run_case overlayfs       0   0     0   0    none "$@" || failed+=(overlayfs)
run_case hdd             100 1000  100 300  none "$@" || failed+=(hdd)
run_case hdd-fragmented  100 150   100 300  none "$@" || failed+=(hdd-fragmented)
run_case sd-card         20  1500  10  100  none "$@" || failed+=(sd-card)
run_case usb2            30  1000  10  150  none "$@" || failed+=(usb2)
run_case cpu-starved     0   0     0   0    0.5  "$@" || failed+=(cpu-starved)
if (( ${#failed[@]} )); then
  echo "cases with failed samples or no result: ${failed[*]}" >&2
  exit 1
fi
