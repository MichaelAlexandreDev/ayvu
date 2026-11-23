"""chrF++: character n-grams up to 6 and word n-grams up to 2, with recall weighted by beta = 2.

It follows sacrebleu's default ``CHRF(word_order=2)`` (sacrebleu 2.x, no lowercasing, whitespace left out
of character n-grams, effective-order averaging), so a score here matches ``sacrebleu -m chrf --chrf-word-order 2``.
It is written out here so the harness adds no dependency; tests pin values computed with sacrebleu itself.
A corpus score sums the statistics of every segment first, as sacrebleu's corpus score does.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

CHAR_ORDER = 6
WORD_ORDER = 2
BETA = 2
_PUNCTUATION = frozenset('!"#$%&\'()*+,-./:;<=>?@[\\]^_`{|}~')


@dataclass(frozen=True)
class ChrfStatistics:
    """``(hypothesis n-grams, reference n-grams, matches)`` per order: characters 1..6, then words 1..2."""

    orders: tuple[tuple[int, int, int], ...]

    def plus(self, other: ChrfStatistics) -> ChrfStatistics:
        return ChrfStatistics(tuple((a + x, b + y, c + z) for (a, b, c), (x, y, z) in zip(self.orders, other.orders)))


def _char_ngrams(text: str, order: int) -> Counter[str]:
    line = "".join(text.split())
    return Counter(line[index:index + order] for index in range(len(line) - order + 1))


def _words(text: str) -> list[str]:
    """Punctuation at the end, or else at the start, of a word is its own token, as in sacrebleu."""
    tokens: list[str] = []
    for word in text.split():
        if len(word) == 1:
            tokens.append(word)
        elif word[-1] in _PUNCTUATION:
            tokens += [word[:-1], word[-1]]
        elif word[0] in _PUNCTUATION:
            tokens += [word[0], word[1:]]
        else:
            tokens.append(word)
    return tokens


def _word_ngrams(tokens: list[str], order: int) -> Counter[str]:
    return Counter(" ".join(tokens[index:index + order]) for index in range(len(tokens) - order + 1))


def _ngrams(text: str) -> list[Counter[str]]:
    words = _words(text)
    return ([_char_ngrams(text, order) for order in range(1, CHAR_ORDER + 1)]
            + [_word_ngrams(words, order) for order in range(1, WORD_ORDER + 1)])


def _match(hypothesis: Counter[str], reference: Counter[str]) -> tuple[int, int, int]:
    matches = sum(min(count, reference[gram]) for gram, count in hypothesis.items() if gram in reference)
    # sacrebleu does not count a hypothesis n-gram of an order the reference has none of.
    return (sum(hypothesis.values()) if reference else 0, sum(reference.values()), matches)


def statistics(hypothesis: str, reference: str) -> ChrfStatistics:
    return ChrfStatistics(tuple(_match(h, r) for h, r in zip(_ngrams(hypothesis), _ngrams(reference))))


def score(stats: ChrfStatistics) -> float:
    """The F-beta score in [0, 100], averaging precision and recall over the orders both sides have."""
    precision = recall = 0.0
    effective = 0
    for hypothesis, reference, matches in stats.orders:
        if hypothesis > 0 and reference > 0:
            precision += matches / hypothesis
            recall += matches / reference
            effective += 1
    if effective == 0:
        return 0.0
    precision, recall = precision / effective, recall / effective
    if precision + recall == 0:
        return 0.0
    factor = BETA ** 2
    return 100 * (1 + factor) * precision * recall / (factor * precision + recall)


def sentence_chrf(hypothesis: str, reference: str) -> float:
    return score(statistics(hypothesis, reference))


def corpus_chrf(pairs: list[tuple[str, str]]) -> float | None:
    """``pairs`` is ``[(hypothesis, reference), ...]``; ``None`` when there is nothing to score."""
    if not pairs:
        return None
    total = statistics(*pairs[0])
    for hypothesis, reference in pairs[1:]:
        total = total.plus(statistics(hypothesis, reference))
    return score(total)
