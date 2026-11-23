"""chrF++ of the harness against sacrebleu's own numbers.

The expected scores were computed once with sacrebleu 2.6.0 (``uvx --with sacrebleu``, not a project
dependency): ``CHRF(word_order=2)``, signature ``nrefs:1|case:mixed|eff:yes|nc:6|nw:2|space:no|version:2.6.0``.
"""
from __future__ import annotations

import pytest

from benchmarks.harness.chrf import corpus_chrf, sentence_chrf, statistics

SACREBLEU_2_6_0 = [
    ("o gato está no tapete", "o gato estava no tapete", 66.39049689725711),
    ("Para Sherlock Holmes ela é sempre a mulher.", "Para Sherlock Holmes, ela é sempre a mulher.", 89.01935425547461),
    ("Marley estava morto, para começar.", "Marley estava morto: para começar.", 84.17389969545141),
    ("Execute `uv sync --extra dev` agora.", "Rode `uv sync --extra dev` agora!", 81.47862856170836),
    ("totalmente diferente", "nada a ver aqui", 6.605268211496608),
    ("(oi) mundo", "oi mundo", 43.62728730556767),
    ("a", "a", 100.0),
]
SACREBLEU_CORPUS_2_6_0 = 74.30854076247138


@pytest.mark.parametrize(("hypothesis", "reference", "expected"), SACREBLEU_2_6_0)
def test_sentence_scores_match_sacrebleu(hypothesis, reference, expected):
    assert sentence_chrf(hypothesis, reference) == pytest.approx(expected, abs=1e-9)


def test_corpus_score_sums_statistics_before_scoring_as_sacrebleu_does():
    pairs = [(hypothesis, reference) for hypothesis, reference, _ in SACREBLEU_2_6_0]
    assert corpus_chrf(pairs) == pytest.approx(SACREBLEU_CORPUS_2_6_0, abs=1e-9)
    mean = sum(expected for *_, expected in SACREBLEU_2_6_0) / len(SACREBLEU_2_6_0)
    assert corpus_chrf(pairs) != pytest.approx(mean)


def test_identical_disjoint_and_empty_texts():
    assert sentence_chrf("Marley estava morto.", "Marley estava morto.") == 100.0
    assert sentence_chrf("xyz", "abc") == 0.0
    assert sentence_chrf("", "abc") == 0.0
    assert corpus_chrf([]) is None


def test_whitespace_is_left_out_of_character_ngrams_and_punctuation_splits_words():
    assert sentence_chrf("o  gato", "o gato") == 100.0
    # Character bigrams of "ab", then word unigrams of "ab" and "," (split off the word).
    stats = statistics("ab,", "ab,")
    assert stats.orders[1] == (2, 2, 2) and stats.orders[6] == (2, 2, 2)
