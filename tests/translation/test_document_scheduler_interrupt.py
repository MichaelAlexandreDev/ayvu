"""Ctrl+C on the coordinator is announced before the drain, so started documents stop at their next safe point (#335)."""
import signal
from concurrent.futures import Future, wait
from threading import Event, current_thread, main_thread
from types import SimpleNamespace

import pytest

from ayvu.translation import document_scheduler
from ayvu.translation.document_scheduler import DocumentScheduler
from tests.support.sigint_support import ctrl_c_reaches_python  # noqa: F401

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


def test_the_coordinator_returns_to_python_between_slices_while_it_waits(monkeypatch):
    # A SIGINT that lands just before a blocking lock wait is raised only when the wait returns,
    # so the coordinator must not block on one result longer than a slice.
    slices, release = [], Event()

    def counted(futures, timeout):
        slices.append(timeout)
        if len(slices) == 2:
            release.set()
        return wait(futures, timeout)

    monkeypatch.setattr(document_scheduler, "wait", counted)
    scheduler = DocumentScheduler()
    items = [SimpleNamespace(index=i) for i in (1, 2)]

    def execute(item, check):
        assert release.wait(5)
        return item.index

    assert [value for _, value in scheduler.ordered(items, 2, execute)] == [1, 2]
    assert len(slices) >= 2 and set(slices) == {document_scheduler.SIGNAL_SLICE_SECONDS}


def test_a_task_that_raised_timeout_error_is_not_mistaken_for_a_slice():
    failed = Future()
    failed.set_exception(TimeoutError("provider timed out"))
    with pytest.raises(TimeoutError, match="provider timed out"):
        document_scheduler._result(failed)
