"""Fake reviewers for the LLM review (#384): an Ollama server and a remote wire that answer the review schema.

They read the rendered JSON data the way a model would. ``review`` decides each item's entry; by default the
unit "Hello reader." is a major mistranslation with a corrected translation, and the others are
fine. No real provider and no internet is used.
"""
from __future__ import annotations

import json

import pytest

from tests.support.ollama_fakes import FakeOllama, chat_answer


def default_review(item: dict) -> dict:
    if "Hello reader" in item["source"]:
        return {"finding": "mistranslation", "severity": "major",
                "suggested_text": item["translation"].replace("PT:", "REVISTO:"), "reason": "The tone is off."}
    return {"finding": "none", "severity": None, "suggested_text": None, "reason": None}


def review_text(user: str, review=default_review) -> str:
    items = json.loads(user)["items"]
    return json.dumps({"reviews": [{"id": item["id"], **review(item)} for item in items]}, ensure_ascii=False)


class ReviewingOllama(FakeOllama):
    """A fake Ollama whose chat answers the review schema through ``review``, unless a scripted step says else."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.review = default_review

    def _chat(self, body: dict):
        with self._lock:
            step = self.script.pop(0) if self.script else None
        if step is not None:
            return step(body)
        return 200, chat_answer(review_text(body["messages"][1]["content"], self.review)), {}

    def items(self) -> list[dict]:
        return [item for body in self.chat_bodies for item in json.loads(body["messages"][1]["content"])["items"]]


@pytest.fixture
def reviewing_ollama():
    server = ReviewingOllama().start()
    yield server
    server.close()


def remote_review_answer(body):
    """The fake remote wire's answer to a review request: the review schema, through ``default_review``."""
    if not isinstance(body, dict) or "user" not in body:
        return {"ok": True}
    return {"output": review_text(body["user"])}
