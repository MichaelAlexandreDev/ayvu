"""Which terms protection keeps from the provider: real commands and identifiers, never ordinary prose (#444)."""
from __future__ import annotations

import pytest

from ayvu.content.protection import protected_content_is_intact, special_term_spans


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


@pytest.mark.parametrize("text", [
    "Use it and/or share it.",
    "The input/output pairs matter.",
    "Weigh the pros/cons first.",
    "Answer yes/no only.",
    "A true/false question.",
    "Run the train/test split.",
    "The model is good/bad at math.",
    "Mix red/green/blue light.",
    "Contact our corporate/institu",
    "Both pre-training/fine-tuning steps cost money.",
    "It ends with and/or.",
], ids=["and-or", "input-output", "pros-cons", "yes-no", "true-false", "train-test", "good-bad", "three-words",
        "broken-word", "hyphenated", "sentence-end"])
def test_a_slash_between_plain_words_is_prose(text):
    assert protected(text) == []


@pytest.mark.parametrize("text,terms", [
    ("Open src/ayvu/cli.py first.", ["src/ayvu/cli.py"]),
    ("See docs/v2 for it.", ["docs/v2"]),
    ("Read example.com/docs today.", ["example.com/docs"]),
    ("Run ./run.sh now.", ["./run.sh"]),
    ("Look in /usr/bin today.", ["/usr/bin"]),
    ("Go to a/b/c/d now.", ["a/b/c/d"]),
    ("Edit my_dir/notes now.", ["my_dir/notes"]),
    ("Use and/or.txt here.", ["and/or.txt"]),
], ids=["file", "digit", "domain", "relative-dot", "absolute", "four-parts", "underscore", "extension"])
def test_real_paths_with_slashes_stay_protected(text, terms):
    assert protected(text) == terms


def test_a_translated_slash_pair_passes_the_result_check():
    assert protected_content_is_intact("Use the licenses and/or rights.", "Use as licenças e/ou direitos.")
    assert not protected_content_is_intact("Open src/ayvu/cli.py first.", "Abra src/ayvu/cli_pt.py primeiro.")


@pytest.mark.parametrize("text", [
    "See oreilly.com and http://oreilly.com.",
    "Visit http://oreilly.com or write to corporate@oreilly.com.",
    "Open https://example.org/a and https://example.org/a/b today.",
], ids=["bare-and-url", "url-and-email", "url-inside-url"])
def test_a_term_inside_a_longer_one_passes_its_own_check(text):
    assert protected_content_is_intact(text, text)


def test_losing_a_term_that_also_sits_inside_a_longer_one_is_refused():
    original = "See oreilly.com and http://oreilly.com."
    assert not protected_content_is_intact(original, "Veja e http://oreilly.com.")
    assert not protected_content_is_intact(original, "Veja oreilly.com e o site.")


def test_a_suffix_glued_to_a_protected_marker_is_not_an_option():
    request = "The web is full of __AYVU_PROTECTED_1__-optimized text."
    assert protected(request) == ["__AYVU_PROTECTED_1__"]
    assert protected_content_is_intact(request, "A web está cheia de textos __AYVU_PROTECTED_1__-otimizados.")


def test_an_option_after_a_marker_and_a_space_stays_protected():
    assert protected("Run __AYVU_PROTECTED_0__ --verbose now.") == ["__AYVU_PROTECTED_0__", "--verbose"]
