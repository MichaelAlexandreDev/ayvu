"""Which terms protection keeps from the provider: real commands and identifiers, never ordinary prose (#444)."""
from __future__ import annotations

import pytest

from ayvu.content.protection import special_term_spans


def protected(text: str) -> list[str]:
    return [text[span.start:span.end] for span in special_term_spans(text)]


@pytest.mark.parametrize("text", [
    "It cost $5 and he paid it gladly. Then he went home to sleep.",
    "She loved poetry and music. He did not care for either of them.",
    "The cargo was unloaded at dawn. The men rested until noon.",
    "A curl of smoke rose from the chimney. Nobody noticed it.",
    "The lymph node was swollen. The doctor frowned.",
    "Item #1 is free, and the rest > nothing at all.",
    "CHAPTER ONE",
    "THE END",
    "CHAPTER IV",
    "He shouted: I LOVE YOU, and left.",
], ids=["dollar", "poetry", "cargo", "curl", "node", "hash-and-greater", "heading", "end", "roman", "shout"])
def test_ordinary_prose_is_not_protected(text):
    assert protected(text) == []


@pytest.mark.parametrize("text,terms", [
    ("$ git status --short", ["$ git status --short"]),
    ("# install the tools first", ["# install the tools first"]),
    ("git status --short", ["git status --short"]),
    ("Use pip --version to check it.", ["pip --version to check it"]),
    ("Run git clone https://example.org/a.git now.", ["git clone https://example.org/a.git now"]),
    ("Then pip install -r requirements.txt.", ["pip install -r requirements.txt"]),
    ("Call getValue and iPhone.", ["getValue", "iPhone"]),
    ("Then run python3 script.py --help to see it.", ["python3 script.py --help to see it"]),
    ("Type `uv sync` now.", ["`uv sync`"]),
    ("Open https://example.com/a now.", ["https://example.com/a"]),
    ("Set $HOME first.", ["$HOME"]),
    ("NASA launched it.", ["NASA"]),
    ("Edit ~/notes/todo.txt now.", ["~/notes/todo.txt"]),
    ("Call foo_bar() twice.", ["foo_bar()"]),
], ids=["prompt", "comment-prompt", "command-at-start", "pip-option", "subcommand-url", "subcommand-option", "camel-case", "python-file", "backticks", "url", "variable",
        "acronym", "path", "function"])
def test_commands_and_identifiers_stay_protected(text, terms):
    assert protected(text) == terms
