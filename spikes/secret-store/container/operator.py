"""Operator steps for the #160 container research. Run only inside the disposable container.

The probe never locks, unlocks or prompts. These steps prepare those states the way an operator
would, and attest which process owns the Secret Service name. Output is closed codes only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import threading

PROMPT_SECONDS = 20


def session():
    """The research venv's SecretStorage, imported only when a step runs."""
    import secretstorage
    from secretstorage.collection import Collection
    return secretstorage, Collection


def lock():
    secretstorage, Collection = session()
    with secretstorage.dbus_init() as bus:
        collection = Collection(bus)
        collection.lock()
        return {"step": "lock", "locked": collection.is_locked()}


def unlock_attempt():
    """Ask the service to unlock; headless, its prompt has no one to answer it."""
    secretstorage, Collection = session()
    outcome = {}

    def attempt():
        try:
            with secretstorage.dbus_init() as bus:
                dismissed = Collection(bus).unlock()
                outcome["result"] = "dismissed" if dismissed else "unlocked"
        except Exception as error:  # Only the exception class leaves this helper.
            outcome["result"] = "error:" + type(error).__name__

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(PROMPT_SECONDS)
    result = outcome.get("result", "no_answer_within_timeout")
    with secretstorage.dbus_init() as bus:
        still_locked = Collection(bus).is_locked()
    return {"step": "unlock_attempt", "result": result, "locked_after": still_locked}


def identity():
    """Attest the owner of org.freedesktop.secrets by process, executable and package."""
    from jeepney.bus_messages import message_bus
    from jeepney.wrappers import unwrap_msg
    secretstorage, _ = session()
    with secretstorage.dbus_init() as bus:
        owner, = unwrap_msg(bus.send_and_get_reply(message_bus.GetNameOwner("org.freedesktop.secrets")))
        pid, = unwrap_msg(bus.send_and_get_reply(message_bus.GetConnectionUnixProcessID(owner)))
    executable = os.readlink(f"/proc/{pid}/exe")
    package = subprocess.run(["pacman", "-Qo", executable], capture_output=True, text=True).stdout.split()
    return {"step": "identity", "executable": executable,
            "package": " ".join(package[-2:]) if package else "unowned",
            "same_uid": process_uid(pid) == os.getuid()}


def process_uid(pid):
    return Path(f"/proc/{pid}").stat().st_uid


STEPS = {"lock": lock, "unlock-attempt": unlock_attempt, "identity": identity}

if __name__ == "__main__":
    print(json.dumps(STEPS[sys.argv[1]](), sort_keys=True))
