"""Ctrl+C on the coordinator is announced before the drain, so started documents stop at their next safe point (#335)."""
import signal
from threading import Event, current_thread, main_thread
from types import SimpleNamespace

import pytest

from ayvu.translation.document_scheduler import DocumentScheduler

pytestmark = pytest.mark.skipif(not hasattr(signal, "pthread_kill"), reason="needs POSIX thread signals")


def _ctrl_c():
    signal.pthread_kill(main_thread().ident, signal.SIGINT)


def test_an_interrupt_while_the_coordinator_waits_is_announced_before_the_drain():
    announced, waiting, admitted, calls = Event(), Event(), [], []

    def checkpoint():
        # The coordinator's check before it waits on the first result, once both documents are admitted.
        if current_thread() is main_thread() and len(admitted) == 2:
            waiting.set()

    scheduler = DocumentScheduler(checkpoint, interrupt=lambda: (calls.append("announced"), announced.set()))
    items = [SimpleNamespace(index=i) for i in (1, 2)]

    def execute(item, check):
        if item.index == 1:
            assert waiting.wait(5)
            _ctrl_c()
            # A started document only learns of Ctrl+C through the announcement, and the drain waits for it.
            if announced.wait(5):
                calls.append("stopped")
        return item.index

    with pytest.raises(KeyboardInterrupt):
        list(scheduler.ordered(items, 2, execute, admitted.append))
    assert calls == ["announced", "stopped"]


def test_a_single_worker_needs_no_announcement():
    calls = []
    scheduler = DocumentScheduler(interrupt=lambda: calls.append("announced"))

    def execute(item, check):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        list(scheduler.ordered([SimpleNamespace(index=1)], 1, execute))
    assert calls == []


def test_a_finished_book_is_never_announced():
    calls = []
    scheduler = DocumentScheduler(interrupt=lambda: calls.append("announced"))
    items = [SimpleNamespace(index=i) for i in (1, 2, 3)]
    assert [value for _, value in scheduler.ordered(items, 2, lambda item, check: item.index)] == [1, 2, 3]
    assert calls == []
