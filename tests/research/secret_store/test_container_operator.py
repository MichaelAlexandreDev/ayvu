"""Operator steps of the #160 container research. Fakes here are not keyring evidence."""
from __future__ import annotations

from contextlib import nullcontext
import importlib.util
import json
import sys
import threading
from types import ModuleType, SimpleNamespace

import pytest

from tests.support.paths import PROJECT_ROOT

spec = importlib.util.spec_from_file_location(
    "secret_store_container_operator", PROJECT_ROOT / "spikes/secret-store/container/operator.py")
operator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(operator)

PRIVATE = "/home/someone/.local/share/keyrings/login.keyring"


def fake_session(monkeypatch, unlock):
    class Collection:
        def __init__(self, bus):
            pass

        def unlock(self):
            return unlock()

        def is_locked(self):
            return True

    module = SimpleNamespace(dbus_init=lambda: nullcontext(object()))
    monkeypatch.setattr(operator, "session", lambda: (module, Collection))


def test_unlock_attempt_reports_only_the_exception_class(monkeypatch):
    def unlock():
        raise RuntimeError(PRIVATE)

    fake_session(monkeypatch, unlock)
    result = operator.unlock_attempt()
    assert result == {"step": "unlock_attempt", "result": "error:RuntimeError", "locked_after": True}
    assert PRIVATE not in json.dumps(result)


def test_unlock_attempt_gives_up_when_no_one_answers_the_prompt(monkeypatch):
    answered = threading.Event()
    fake_session(monkeypatch, lambda: answered.wait(5))
    monkeypatch.setattr(operator, "PROMPT_SECONDS", 0.05)
    try:
        assert operator.unlock_attempt()["result"] == "no_answer_within_timeout"
    finally:
        answered.set()


def test_identity_names_the_executable_and_package_without_bus_details(monkeypatch):
    bus_messages = ModuleType("jeepney.bus_messages")
    bus_messages.message_bus = SimpleNamespace(GetNameOwner=lambda name: ("owner", name),
                                               GetConnectionUnixProcessID=lambda owner: ("pid", owner))
    wrappers = ModuleType("jeepney.wrappers")
    wrappers.unwrap_msg = lambda reply: reply
    replies = {"owner": (":1.7",), "pid": (4242,)}
    bus = SimpleNamespace(send_and_get_reply=lambda message: replies[message[0]])
    monkeypatch.setitem(sys.modules, "jeepney.bus_messages", bus_messages)
    monkeypatch.setitem(sys.modules, "jeepney.wrappers", wrappers)
    monkeypatch.setattr(operator, "session",
                        lambda: (SimpleNamespace(dbus_init=lambda: nullcontext(bus)), None))
    monkeypatch.setattr(operator.os, "readlink", lambda path: "/usr/bin/gnome-keyring-daemon")
    monkeypatch.setattr(operator.subprocess, "run", lambda *a, **k: SimpleNamespace(
        stdout="/usr/bin/gnome-keyring-daemon is owned by gnome-keyring 1:51.1-1\n"))
    monkeypatch.setattr(operator, "process_uid", lambda pid: operator.os.getuid())
    result = operator.identity()
    assert result == {"step": "identity", "executable": "/usr/bin/gnome-keyring-daemon",
                      "package": "gnome-keyring 1:51.1-1", "same_uid": True}
    assert ":1.7" not in json.dumps(result) and "4242" not in json.dumps(result)
