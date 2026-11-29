"""Ctrl+C while the coordinator consumes a finished chapter is announced before the drain (#335)."""
from threading import Event
from types import SimpleNamespace

import pytest

from ayvu.translation.document_work import DocumentWork
from ayvu.translation.engine import TextStats


def test_an_interrupt_while_consuming_is_announced_before_the_drain():
    entered, announced, calls = Event(), Event(), []

    class Work(DocumentWork):
        def execute(self, document, index=0, check=None):
            if index == 2:
                entered.set()
                if announced.wait(5):
                    calls.append("stopped")
            return SimpleNamespace(stats=TextStats())

        def consume(self, result, on_status=lambda _: None):
            # Chapter 1 is handed over while chapter 2 is still running.
            assert entered.wait(5)
            raise KeyboardInterrupt

    work = Work(None, None, interrupt=lambda: (calls.append("announced"), announced.set()))
    chapters = [SimpleNamespace(document=None, document_index=i, index=i, name=f"c{i}") for i in (1, 2)]
    observer = SimpleNamespace(on_chapter_start=None, on_text_processed=None, on_chapter_done=None)
    with pytest.raises(KeyboardInterrupt):
        list(work.run(SimpleNamespace(workers=2), chapters, SimpleNamespace(stats=TextStats(), chapters_processed=0), observer))
    assert calls == ["announced", "stopped"]
