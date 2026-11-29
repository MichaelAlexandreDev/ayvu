"""Ctrl+C during a parallel online run: the call in flight ends, nothing new is sent and the book resumes (#335)."""
import signal
from threading import Event, main_thread

import pytest
import requests

from ayvu.jobs import JobState
from ayvu.jobs.execution import CancellationSource
from tests.interfaces.cli.test_cli_rich_workers import Sessions, run
from tests.support.cli_rich_runtime_support import config, isolate, text  # noqa: F401
from tests.support.cli_translate_project_support import _book, _jobs
from tests.support.sigint_support import ctrl_c_reaches_python  # noqa: F401

pytestmark = pytest.mark.skipif(not hasattr(signal, "pthread_kill"), reason="needs POSIX thread signals")
LONG_CHAPTER = "".join(f"<p>Para {i} of the long chapter.</p>" for i in range(1, 13))


@pytest.fixture
def requested(monkeypatch):
    """Set once the run's cancellation is requested, whoever requests it."""
    event, original = Event(), CancellationSource.request

    def request(self, reason_code, now):
        result = original(self, reason_code, now)
        event.set()
        return result
    monkeypatch.setattr(CancellationSource, "request", request)
    return event


def ctrl_c_during(prefix, requested, then=None):
    """A real SIGINT reaches the main thread while a worker sends ``prefix``; that call ends after the stop is asked.

    ``on_post.late`` records a stop that was not asked in time, so the test cannot pass because the call failed.
    """
    def on_post(sent):
        if sent.startswith(prefix) and not on_post.sent:
            on_post.sent = True
            signal.pthread_kill(main_thread().ident, signal.SIGINT)
            if not requested.wait(5):
                on_post.late = True
            if then is not None:
                raise then
    on_post.sent, on_post.late = False, False
    return on_post


def test_ctrl_c_stops_a_started_chapter_at_its_next_unit_and_the_book_resumes(tmp_path, monkeypatch, requested):
    config(tmp_path)
    source = _book(tmp_path / "book.epub", chapter_two=LONG_CHAPTER)
    ctrl_c = ctrl_c_during("Para 3 ", requested)
    result, sessions = run(tmp_path, monkeypatch, source, "--workers", "2", sessions=Sessions(on_post=ctrl_c))
    assert result.exit_code == 1, text(result)
    assert ctrl_c.sent and not ctrl_c.late, "Ctrl+C was not turned into a cancellation request before the drain"
    assert [post for post in sessions.posts if post.startswith("Para")] == [f"Para {i} of the long chapter." for i in (1, 2, 3)]
    assert _jobs(tmp_path)[-1].state is JobState.CANCELLED and not (tmp_path / "out.epub").exists()
    assert all(session.closed for session in sessions.created)

    from tests.support.cli_rich_runtime_support import runner
    from ayvu.interfaces.cli import app as cli
    resumed = Sessions()
    monkeypatch.setattr("ayvu.providers.libretranslate.client.requests.Session", resumed)
    finished = runner.invoke(cli.app, ["--mode", "developer", "resume"], input="s\n")
    assert finished.exit_code == 0, text(finished)
    assert (tmp_path / "out.epub").exists()
    # Only the unit that was in flight is asked again: what was cached before Ctrl+C is reused.
    assert [post for post in resumed.posts if post.startswith("Para")] == [f"Para {i} of the long chapter." for i in range(3, 13)]


def test_ctrl_c_during_a_failing_call_sends_no_retry(tmp_path, monkeypatch, requested):
    config(tmp_path)
    source = _book(tmp_path / "book.epub")
    hung = ctrl_c_during("Goodbye", requested, then=requests.exceptions.Timeout("slow"))
    result, sessions = run(tmp_path, monkeypatch, source, "--workers", "2", "--retries", "2",
                           sessions=Sessions(on_post=hung))
    assert result.exit_code == 1, text(result)
    assert hung.sent and not hung.late, "Ctrl+C was not turned into a cancellation request before the drain"
    assert sessions.posts.count("Goodbye reader.") == 1
    assert _jobs(tmp_path)[-1].state is JobState.CANCELLED
