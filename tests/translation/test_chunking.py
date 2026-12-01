import random

import pytest

from ayvu.translation.chunking import keep_outer_whitespace, split_text


def test_split_text_keeps_short_text_unchanged():
    assert split_text("short text", limit=20) == ["short text"]


def test_split_text_splits_without_losing_order():
    text = "First sentence. Second sentence. Third sentence."
    chunks = split_text(text, limit=25)
    assert "".join(chunks) == text
    assert all(len(chunk) <= 25 for chunk in chunks)


def test_split_text_avoids_cutting_words_when_possible():
    chunks = split_text("alpha beta gamma delta", limit=12)
    assert chunks == ["alpha beta ", "gamma delta"]  # #450: the separating space stays with the chunk before it



@pytest.mark.parametrize("seed", range(60))
def test_joined_chunks_give_back_the_text_for_any_text_and_limit(seed):
    # #450: a unit longer than the limit without sentence punctuation lost the space at every word split.
    rng = random.Random(seed)
    words = ["".join(rng.choice("abcdefghij") for _ in range(rng.randint(1, 30))) for _ in range(rng.randint(1, 120))]
    text = "".join(word + rng.choice([" ", "  ", "\n", " \n ", ". ", "! ", "\n\n"]) for word in words).strip()
    limit = rng.randint(1, 80)
    chunks = split_text(text, limit=limit)
    assert "".join(chunks) == text and all(len(chunk) <= limit for chunk in chunks)


@pytest.mark.parametrize("chunk,translated,expected", [
    (" Second sentence.", "Segunda frase.", " Segunda frase."),
    ("alpha beta ", "alfa beta", "alfa beta "),
    ("\n word\n", "  palavra ", "\n palavra\n"),
    ("   ", "x", "   "),
])
def test_an_answer_takes_its_chunks_outer_whitespace(chunk, translated, expected):
    assert keep_outer_whitespace(chunk, translated) == expected
