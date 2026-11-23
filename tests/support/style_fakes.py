"""Invented book text and a fake model for the translation style (#419), driving the real LLM core.

The passages describe no real book. ``FakeStyleModel`` answers a translation request through the structured schema,
marking each version with the style its system text names (and ``redo`` when the request carries a reviewer's note),
and answers a review request through the review schema with the verdict ``verdict`` gives for that version. It
records every request; nothing leaves the process.
"""
from __future__ import annotations

import json

from ayvu.providers.llm import STYLE_TEXT, FinishReason, ModelResponse

NARRATIVE = (
    "The lamplighter came down the narrow street a little after five, when the fog had already settled over the "
    "roofs and the shop windows glowed like small lanterns in the grey. He carried his ladder on one shoulder and "
    "his pole in the other hand, and he stopped at every post without hurry, as a man does who has made the same "
    "round for thirty winters. The baker was closing his shutters, the cobbler was counting the day's coins at his "
    "bench, and somewhere behind the church a dog barked twice and then thought better of it. Nobody looked up at "
    "the lamplighter, and he did not expect them to; the light he left behind him was thanks enough.")
DIALOGUE = (
    "“You are late again,” said the old clerk, without lifting his eyes from the ledger.",
    "“The coach lost a wheel at the bridge, sir, and we waited an hour in the rain for the smith.”",
    "“An hour in the rain, and not a minute of it spent thinking how to explain yourself to me?”",
    "“I thought of little else, sir. I only hoped that the truth would serve better than an excuse.”",
    "“The truth,” the clerk repeated, and he set down his pen at last, as if the word itself were a coin he "
    "meant to weigh before he accepted it. “Very well. Sit down, take off that wet coat, and tell me the rest of "
    "it slowly, for I have the whole evening and no fire worth the name.”",
)


def book_documents() -> tuple[tuple[str, ...], ...]:
    """A short front matter, a narrative chapter and a chapter of dialogue."""
    return (("A Winter Street", "Chapter One"), ("Chapter Two", NARRATIVE), ("Chapter Three", *DIALOGUE))


def style_of(system: str) -> str:
    return next(style for style, text in STYLE_TEXT.items() if text in system)


def clean(_style: str, _redo: bool, _passage: str):
    return ("none", None, None)


class FakeStyleModel:
    """``verdict(style, redo, source)`` gives a review's ``(finding, severity, reason)`` for one version."""

    def __init__(self, verdict=clean, *, fail_reviews: bool = False, interrupt_after: int | None = None) -> None:
        self.verdict, self.fail_reviews, self.interrupt_after = verdict, fail_reviews, interrupt_after
        self.requests = []
        self.closed = 0

    def complete(self, request):
        self.requests.append(request)
        if self.interrupt_after is not None and len(self.requests) > self.interrupt_after:
            raise KeyboardInterrupt
        document = json.loads(request.user)
        if request.system.startswith("You review"):
            if self.fail_reviews:
                return ModelResponse(FinishReason.STOP, "not json")
            reviews = []
            for item in document["items"]:
                style, _, rest = item["translation"].partition("|")
                finding, severity, reason = self.verdict(style, rest.startswith("redo|"), item["source"])
                reviews.append({"id": item["id"], "finding": finding, "severity": severity, "suggested_text": None,
                                "reason": reason})
            return ModelResponse(FinishReason.STOP, json.dumps({"reviews": reviews}), input_tokens=500,
                                 output_tokens=100)
        marker = style_of(request.system) + ("|redo" if "reviewer_note" in document else "")
        text = {"translations": [{"id": item["id"], "text": f"{marker}|PT[{item['text'][:40]}]"}
                                 for item in document["segments"]]}
        return ModelResponse(FinishReason.STOP, json.dumps(text, ensure_ascii=False), input_tokens=400,
                             output_tokens=200)

    def close(self) -> None:
        self.closed += 1

    def translations(self) -> list:
        return [request for request in self.requests if not request.system.startswith("You review")]

    def reviews(self) -> list:
        return [request for request in self.requests if request.system.startswith("You review")]
