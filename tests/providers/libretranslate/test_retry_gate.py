"""A stopped call sends no LibreTranslate retry on its own thread; the request in flight is never interrupted (#335)."""
from __future__ import annotations

from threading import Event, Thread

import pytest
import requests

from ayvu.providers.libretranslate.client import LibreTranslateTranslator
from ayvu.providers.libretranslate.retry_gate import RetryStopped, retries_stop_when, wait_before_retry

from tests.providers.libretranslate.translator_support import FakeSession, make_response


def _translator(responses, stop_after_posts=None, **settings):
    translator = LibreTranslateTranslator(retries=2, **settings)
    translator.session = FakeSession(responses)
    stopped = (lambda: len(translator.session.posts) >= stop_after_posts) if stop_after_posts is not None else None
    return translator, stopped


@pytest.mark.parametrize("failure", [requests.exceptions.Timeout("slow"), requests.exceptions.ConnectionError("down"),
                                     make_response(503, "busy")])
def test_a_retry_is_not_sent_once_the_call_is_stopped(monkeypatch, failure):
    sleeps = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    translator, stopped = _translator([failure, make_response(200, '{"translatedText": "Ola"}')], stop_after_posts=1)
    with retries_stop_when(stopped), pytest.raises(RetryStopped):
        translator.translate("Hello", "en", "pt")
    assert len(translator.session.posts) == 1 and sleeps == []


def test_a_stop_during_the_backoff_still_prevents_the_next_request(monkeypatch):
    stop = Event()
    monkeypatch.setattr("time.sleep", lambda delay: stop.set())
    translator, _ = _translator([requests.exceptions.Timeout("slow"), make_response(200, '{"translatedText": "Ola"}')])
    with retries_stop_when(stop.is_set), pytest.raises(RetryStopped):
        translator.translate("Hello", "en", "pt")
    assert len(translator.session.posts) == 1


def test_without_a_stop_the_retries_are_unchanged(monkeypatch):
    sleeps = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    translator, _ = _translator([requests.exceptions.Timeout("slow"), make_response(503, "busy"),
                                 make_response(200, '{"translatedText": "Ola"}')])
    with retries_stop_when(lambda: False):
        assert translator.translate("Hello", "en", "pt") == "Ola"
    assert len(translator.session.posts) == 3 and sleeps == [0.5, 1.0]


def test_the_stop_belongs_to_the_thread_that_set_it():
    entered, release = Event(), Event()

    def other():
        with retries_stop_when(lambda: True):
            entered.set()
            release.wait(5)

    thread = Thread(target=other)
    thread.start()
    try:
        assert entered.wait(5)
        wait_before_retry(0)
    finally:
        release.set()
        thread.join()


def test_an_inner_stop_adds_to_the_outer_one_and_gives_it_back():
    outer = Event()
    with retries_stop_when(outer.is_set):
        with retries_stop_when(lambda: True), pytest.raises(RetryStopped):
            wait_before_retry(0)
        with retries_stop_when(lambda: False):
            wait_before_retry(0)
            outer.set()
            with pytest.raises(RetryStopped):
                wait_before_retry(0)
        outer.clear()
        wait_before_retry(0)
    wait_before_retry(0)
