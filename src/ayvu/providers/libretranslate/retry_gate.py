"""The wait before a LibreTranslate retry, and the stop a cancelled call puts on it (#335).

A parallel worker runs its document inside ``retries_stop_when(stopped)``, and the rich adapter does the same for a
call whose request carries a cancellation. On that thread, once any enclosing ``stopped()`` is true,
``wait_before_retry`` raises ``RetryStopped`` instead of letting the next attempt go out, both before and after its
wait. The request already in flight is never interrupted: it ends within its timeout. Outside a stop, and on any
other thread, retries and backoff are exactly as before.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager


class RetryStopped(Exception):
    """A retry was not sent, because the call it belongs to was stopped."""


_gate = threading.local()


@contextmanager
def retries_stop_when(stopped: Callable[[], bool]) -> Iterator[None]:
    previous = getattr(_gate, "stopped", None)
    _gate.stopped = stopped if previous is None else (lambda: previous() or stopped())
    try:
        yield
    finally:
        _gate.stopped = previous


def _refuse_if_stopped() -> None:
    stopped = getattr(_gate, "stopped", None)
    if stopped is not None and stopped():
        raise RetryStopped()


def wait_before_retry(delay: float) -> None:
    _refuse_if_stopped()
    time.sleep(delay)
    _refuse_if_stopped()
