"""The two passages of a book its style samples are translated from (#419), chosen from its visible text.

No I/O: the caller gives the visible text of each spine document, in reading order, as ``ayvu extract`` reads it.
A passage is consecutive fragments of one document, of at least ``SAMPLE_WORDS`` words and at most
``MAX_PASSAGE_CHARS`` characters. One passage is narrative (no dialogue at all) and one has dialogue (two lines of
it or more); each is the one that starts nearest ``ANCHOR`` of the book, away from the front matter and the
licence pages at its ends. A book without both falls back to its longest passages, and says so (``short``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SAMPLE_WORDS = 100
MAX_PASSAGE_CHARS = 1500
ANCHOR = 0.4  # where in the book, by words, the passages are looked for first
NARRATIVE, DIALOGUE, LONGEST = "narrative", "dialogue", "longest"
_DIALOGUE_OPENERS = ('"', "“", "«", "„", "‘", "—", "–")
_QUOTES = re.compile(r"[\"“”«»„]")
_SENTENCE_END = re.compile(r"[.!?…][\"”»’)]?\s")
_HEADING_WORDS = 4


@dataclass(frozen=True, repr=False)
class SamplePassage:
    kind: str
    text: str

    def __repr__(self) -> str:
        return f"SamplePassage(kind={self.kind!r}, words={self.words})"

    @property
    def words(self) -> int:
        return len(self.text.split())


@dataclass(frozen=True, repr=False)
class StylePassages:
    """``short`` says a book had no narrative or no dialogue passage of ``SAMPLE_WORDS`` words."""

    passages: tuple[SamplePassage, ...]
    short: bool

    def __repr__(self) -> str:
        return f"StylePassages(passages={len(self.passages)}, short={self.short})"


@dataclass(frozen=True)
class _Window:
    start: int  # the book's words before it
    first: int  # global index of its first fragment
    last: int
    text: str
    dialogue_lines: int

    @property
    def words(self) -> int:
        return len(self.text.split())

    def overlaps(self, other: _Window) -> bool:
        return self.first <= other.last and other.first <= self.last


def _clip(text: str, limit: int) -> str:
    """A fragment longer than a passage may be, cut after its last sentence that fits, or else at a word."""
    if len(text) <= limit:
        return text
    ends = [match.end() for match in _SENTENCE_END.finditer(text[:limit + 1])]
    cut = ends[-1] if ends else text.rfind(" ", 0, limit + 1)
    return text[:cut if cut > 0 else limit].strip()


def is_dialogue(fragment: str) -> bool:
    return fragment.startswith(_DIALOGUE_OPENERS) or "“" in fragment


def _windows(documents: tuple[tuple[str, ...], ...], words: int, limit: int) -> list[_Window]:
    """From each fragment that is not a heading, the shortest run of the document's fragments that reaches
    ``words`` words within ``limit`` characters, or as much as fits."""
    found: list[_Window] = []
    position = index = 0
    for document in documents:
        fragments = [" ".join(item.split()) for item in document]
        fragments = [item for item in fragments if item]
        offsets = [position]
        for item in fragments:
            offsets.append(offsets[-1] + len(item.split()))
        for start, first in enumerate(fragments):
            if len(first.split()) < _HEADING_WORDS and not is_dialogue(first):
                continue
            parts = [_clip(first, limit)]
            end = start
            while sum(len(part.split()) for part in parts) < words and end + 1 < len(fragments):
                following = fragments[end + 1]
                if len("\n".join(parts)) + 1 + len(following) > limit:
                    break
                parts.append(following)
                end += 1
            found.append(_Window(offsets[start], index + start, index + end, "\n".join(parts),
                                 sum(1 for part in parts if is_dialogue(part))))
        position, index = offsets[-1], index + len(fragments)
    return found


def _nearest(windows: list[_Window], anchor: float, taken: tuple[_Window, ...] = ()) -> _Window | None:
    available = [window for window in windows if not any(window.overlaps(other) for other in taken)]
    return min(available, key=lambda window: (abs(window.start - anchor), window.first), default=None)


def select_passages(documents: tuple[tuple[str, ...], ...], *, words: int = SAMPLE_WORDS,
                    limit: int = MAX_PASSAGE_CHARS) -> StylePassages:
    """A narrative passage and a dialogue passage, or the book's longest passages when it lacks one of them.

    A book with no visible text gives no passage; a book of one passage gives one.
    """
    windows = _windows(documents, words, limit)
    if not windows:
        return StylePassages((), True)
    anchor = ANCHOR * max(window.start + window.words for window in windows)
    long_enough = [window for window in windows if window.words >= words]
    narrative = _nearest([window for window in long_enough
                          if window.dialogue_lines == 0 and not _QUOTES.search(window.text)], anchor)
    dialogue = _nearest([window for window in long_enough if window.dialogue_lines >= 2], anchor,
                        () if narrative is None else (narrative,))
    chosen = [(NARRATIVE, narrative), (DIALOGUE, dialogue)]
    short = narrative is None or dialogue is None
    if short:
        longest = sorted(windows, key=lambda window: (-window.words, window.first))
        taken = tuple(window for _kind, window in chosen if window is not None)
        for slot, (kind, window) in enumerate(chosen):
            if window is None:
                extra = next((item for item in longest if not any(item.overlaps(other) for other in taken)), None)
                chosen[slot] = (LONGEST, extra)
                taken = taken if extra is None else (*taken, extra)
    return StylePassages(tuple(SamplePassage(kind, window.text) for kind, window in chosen if window is not None),
                         short)
