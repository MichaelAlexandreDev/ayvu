#!/usr/bin/env bash
# Runs inside the container. Each state gets its own HOME, runtime folder and session bus, so its
# keyring starts empty and nothing is shared between states. One JSON line per observation.
set -uo pipefail
session=/home/research/spike/container/session.sh

state() {
  local name="$1" home runtime
  shift
  home="$(mktemp -d)"
  runtime="$(mktemp -d)"
  HOME="$home" XDG_RUNTIME_DIR="$runtime" dbus-run-session -- bash "$session" "$@" \
    | sed "s/^/{\"state\": \"$name\", \"observation\": /; s/\$/}/"
  rm -rf "$home" "$runtime"
}

state unlocked unlocked identity probe:native
state locked unlocked lock probe:native unlock-attempt probe:native
state no-collection started identity probe:native
for case in missing-bus missing-service null fail environment property chain unexpected spoofed; do
  state refusals unlocked "probe:$case"
done
