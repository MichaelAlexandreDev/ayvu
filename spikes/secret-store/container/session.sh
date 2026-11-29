#!/usr/bin/env bash
# One private session bus: start GNOME Keyring in the requested mode, then run each step in order.
# Usage (inside dbus-run-session): session.sh unlocked|started STEP...
set -uo pipefail
python=/home/research/venv/bin/python
spike=/home/research/spike
case "$1" in
  unlocked) printf %s research-only-password | gnome-keyring-daemon --unlock --components=secrets >/dev/null 2>&1 ;;
  started) gnome-keyring-daemon --start --components=secrets >/dev/null 2>&1 ;;
  *) echo "unknown mode" >&2; exit 2 ;;
esac
shift
for step in "$@"; do
  if [[ "$step" == probe:* ]]; then
    work="$(mktemp -d /tmp/p.XXXX)"
    "$python" -I "$spike/probe.py" --case "${step#probe:}" --work-root "$work"
  else
    "$python" -I "$spike/container/operator.py" "$step"
  fi
done
