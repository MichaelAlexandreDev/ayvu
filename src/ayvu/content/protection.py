"""Keeps technical terms and placeholders out of a provider's hands, and checks they survived.

Pure text rules with no knowledge of any format, moved unchanged from the HTML module.
"""
from __future__ import annotations

import re
from collections import Counter, deque
from dataclasses import dataclass

PROTECTED_PLACEHOLDER_PREFIX = "__AYVU_PROTECTED_"
PROTECTED_PLACEHOLDER_SUFFIX = "__"
PROTECTED_TOKEN_PATTERN = re.compile(r"__AYVU_PROTECTED_\d+__")
ORDERED_PLACEHOLDER_PATTERN = re.compile(r"__AYVU_(?:TAG|PROTECTED)_\d+__")
# Also recognize common provider rewrites in translations saved by older versions. A match ends with the
# marker: the word after it is letters only (``PROTECTED``, ``PROTEGIDO``), never the next word of the text,
# which a translation changes.
INTERNAL_MARKER_PATTERN = re.compile(
    r"AYVU[\W_]+(?:PROTECT[A-Z]*|PROTEG[A-Z]*|TAG)(?:[\W_]*\d+)?_*", re.I
)
PROTECTED_TERM_SCAN_STEP_MULTIPLIER = 4
MIN_PROTECTED_TERM_SCAN_STEPS = 256
TAG_TOKEN_PATTERN = re.compile(r"__AYVU_TAG_(\d+)__")


_COMMAND = r"(?:ayvu|uv|git|docker|pip|python3?|pytest|curl|wget|npm|node|cargo|poetry)"
# A command argument: a dot only inside it, so a sentence end stops the command (#444).
_ARGUMENT = r"(?:\.{1,2}/|~/)?[^\s`<>(),;!?.]+(?:\.[^\s`<>(),;!?.]+)*"
# Prose: two or three words of letters (an inner hyphen allowed) joined by slashes, ending before anything that
# would make it a path (another part, a digit, an underscore, a file extension); a sentence end is allowed.
_PLAIN_WORD = r"[A-Za-z]+(?:-[A-Za-z]+)*"
_SLASHED_WORDS = rf"(?:{_PLAIN_WORD}/){{1,2}}{_PLAIN_WORD}(?![\w/-]|\.[\w/])"
OPTION_PATTERN = re.compile(r"(?<!\w)--?[A-Za-z][A-Za-z0-9-]*(?:=[^\s`<>()]+)?")
STRUCTURAL_TERM_PATTERNS = (
    PROTECTED_TOKEN_PATTERN,
    TAG_TOKEN_PATTERN,
    re.compile(r"`[^`\n]+`"),
    re.compile(r"\{\{[^{}\n]+\}\}"),
    re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}"),
    re.compile(r"%(?:\([A-Za-z_][A-Za-z0-9_]*\))?[sd]"),
    # #444: a prompt only at the start of a line, followed by command-shaped text, so `$5` or `#1` are prose.
    re.compile(r"(?m)^[ \t]*[$#>][ \t]+(?=[a-z./~])[^\n]+"),
    # A command at the start of a line, or anywhere when its first argument, or the one after a subcommand word,
    # is an option, a path or a file (`git clone https://...`, `pip install -r requirements.txt`).
    re.compile(rf"(?m)^[ \t]*{_COMMAND}(?:[ \t]+{_ARGUMENT})+"),
    re.compile(rf"(?<![\w-]){_COMMAND}(?=[ \t]+(?:[a-z][a-z-]*[ \t]+)?"
               rf"(?:--?[A-Za-z]|\.{{0,2}}/|~/|[^\s`<>(),;!?.]+[./=@][^\s`<>(),;!?.]))(?:[ \t]+{_ARGUMENT})+"),
    re.compile(r"https?://[^\s`<>()\"']+"),
    re.compile(r"(?<![\w./-])(?:~|\.{1,2})?/[^\s`<>()\"']+"),
    # A relative path, but not two or three plain words joined by slashes (`and/or`, `input/output`, #464).
    re.compile(rf"(?<![\w./-])(?!{_SLASHED_WORDS})(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+"),
    re.compile(r"(?<![\w./-])[A-Za-z]:\\[^\s`<>()\"']+"),
    re.compile(r"(?<![\w.-])v?\d+\.\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?\b"),
    OPTION_PATTERN,
    re.compile(r"(?<!\w)\$[A-Z_][A-Z0-9_]*\b"),
    # A dotted identifier (`os.path`), but not an abbreviation of single letters (`i.e.`, `e.g.`, `U.S.`, #465).
    re.compile(r"\b(?!(?:[A-Za-z]\.)+[A-Za-z]\b)[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+\b"),
    re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*\(\)"),
    re.compile(r"\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]*\b"),
)
# Names: they must survive a translation, but a model may see them. Hidden behind a marker, a name cannot move
# where the target language puts it (`NVIDIA’s tools` is `as ferramentas da NVIDIA`), and the model loses the
# meaning of the sentence (#465). Only a translator with no language model gets them masked.
NAME_TERM_PATTERNS = (
    re.compile(r"\b[A-Za-z]*[a-z][A-Z][A-Za-z0-9]*\b"),  # camelCase; an all-capitals word is the next rule's
    # An acronym, not a word of an all-capitals run such as a heading (`CHAPTER ONE`, `THE END`).
    re.compile(r"(?<![A-Z] )\b[A-Z][A-Z0-9_]{2,}\b(?! [A-Z]\b| [A-Z]{2})"),
)
SPECIAL_TERM_PATTERNS = (*STRUCTURAL_TERM_PATTERNS, *NAME_TERM_PATTERNS)


@dataclass(frozen=True)
class ProtectedSpan:
    start: int
    end: int


@dataclass(frozen=True)
class ProtectedText:
    text: str
    terms: tuple[tuple[str, str], ...] = ()

    def restore(self, translated: str) -> str:
        originals = dict(self.terms)
        return PROTECTED_TOKEN_PATTERN.sub(
            lambda match: originals.get(match.group(0), match.group(0)), translated
        )


@dataclass(frozen=True)
class TextParts:
    leading: str
    core: str
    trailing: str

    @classmethod
    def from_text(cls, text: str) -> "TextParts":
        leading = text[: len(text) - len(text.lstrip())]
        trailing = text[len(text.rstrip()) :]
        return cls(leading=leading, core=text.strip(), trailing=trailing)

    def restore(self, core: str) -> str:
        return self.leading + core + self.trailing


def protected_content_is_intact(original: str, translated: str, *, names: bool = True) -> bool:
    """Markers, structural terms and, unless ``names=False``, names of ``original`` survive in ``translated``.

    A prompted model sees names and may translate an all-capitals word that is not one (`DATA` is `DADOS`, #465):
    its translations are checked with ``names=False``.
    """
    extra_markers = _markers(translated) - _markers(original)
    if extra_markers:
        return False
    if ORDERED_PLACEHOLDER_PATTERN.findall(original) != ORDERED_PLACEHOLDER_PATTERN.findall(
        translated
    ):
        return False
    terms = _lexical(Counter(original[span.start:span.end] for span in special_term_spans(original, names=names)))
    # A term can also sit inside a longer one (`oreilly.com` in `http://oreilly.com`, #464): the translation keeps
    # every occurrence the scan finds in the original, nested ones included, so the original passes its own check.
    expected = _scanned_terms(original, terms) if terms else Counter()
    return expected is not None and protected_terms_are_intact(translated, expected)


def _markers(text: str) -> Counter[str]:
    """Internal markers by what they are, not how they are spelled: the underscores a match ends with run into the
    next marker when two touch (`__AYVU_TAG_1____AYVU_TAG_2__`), so `AYVU_TAG_1__` and `AYVU_TAG_1____` are one (#465).
    """
    return Counter(re.sub(r"[\W_]+", "_", marker).strip("_").upper() for marker in INTERNAL_MARKER_PATTERN.findall(text))


def protected_terms_are_intact(text: str, terms: Counter[str]) -> bool:
    lexical_terms = _lexical(terms)
    if not lexical_terms:
        return True
    return _scanned_terms(text, lexical_terms, limits=lexical_terms) == lexical_terms


def _lexical(terms: Counter[str]) -> dict[str, int]:
    return {
        term: count
        for term, count in terms.items()
        if not TAG_TOKEN_PATTERN.fullmatch(term)
        and not PROTECTED_TOKEN_PATTERN.fullmatch(term)
    }


def _scanned_terms(text: str, terms: dict[str, int], *, limits: dict[str, int] | None = None) -> Counter[str] | None:
    """Occurrences of ``terms`` in ``text`` between non-word characters, or None past the scan budget or a limit."""
    # Tag placeholders are boundaries around visible text, even though their
    # underscores would otherwise make an adjacent identifier look concatenated.
    searchable = TAG_TOKEN_PATTERN.sub(lambda match: " " * len(match.group(0)), text)
    searchable = PROTECTED_TOKEN_PATTERN.sub(
        lambda match: " " * len(match.group(0)), searchable
    )
    transitions, outputs, failures, output_links = _term_automaton(terms)
    found: Counter[str] = Counter()
    scan_budget = max(
        MIN_PROTECTED_TERM_SCAN_STEPS,
        len(searchable) * PROTECTED_TERM_SCAN_STEP_MULTIPLIER,
    )
    scan_steps = 0
    state = 0
    for end, character in enumerate(searchable):
        while state and character not in transitions[state]:
            state = failures[state]
        state = transitions[state].get(character, 0)
        after = searchable[end + 1] if end + 1 < len(searchable) else ""
        if _is_word_character(after):
            continue
        output_state = state if outputs[state] else output_links[state]
        while output_state is not None:
            for term in outputs[output_state]:
                scan_steps += 1
                if scan_steps > scan_budget:
                    return None
                start = end - len(term) + 1
                before = searchable[start - 1] if start else ""
                if _is_word_character(before):
                    continue
                found[term] += 1
                if limits is not None and found[term] > limits[term]:
                    return None
            output_state = output_links[output_state]
    return found


def _term_automaton(terms: dict[str, int]):
    """An Aho-Corasick automaton over ``terms``: transitions, outputs, failure links and output links."""
    transitions: list[dict[str, int]] = [{}]
    outputs: list[list[str]] = [[]]
    failures = [0]
    output_links: list[int | None] = [None]
    for term in terms:
        state = 0
        for character in term:
            next_state = transitions[state].get(character)
            if next_state is None:
                next_state = len(transitions)
                transitions[state][character] = next_state
                transitions.append({})
                outputs.append([])
                failures.append(0)
                output_links.append(None)
            state = next_state
        outputs[state].append(term)

    pending = deque(transitions[0].values())
    while pending:
        state = pending.popleft()
        for character, next_state in transitions[state].items():
            fallback = failures[state]
            while fallback and character not in transitions[fallback]:
                fallback = failures[fallback]
            failures[next_state] = transitions[fallback].get(character, 0)
            failure_state = failures[next_state]
            output_links[next_state] = (
                failure_state if outputs[failure_state] else output_links[failure_state]
            )
            pending.append(next_state)
    return transitions, outputs, failures, output_links


def _is_word_character(character: str) -> bool:
    return character == "_" or character.isalnum()


def protect_special_terms(text: str, *, names: bool = True) -> ProtectedText:
    """Masks every special term; with ``names=False`` names stay visible and are only checked afterwards."""
    spans = special_term_spans(text, names=names)
    if not spans:
        return ProtectedText(text=text)

    protected_parts: list[str] = []
    terms: list[tuple[str, str]] = []
    cursor = 0
    for span in spans:
        placeholder = _protected_placeholder(len(terms))
        protected_parts.append(text[cursor : span.start])
        protected_parts.append(placeholder)
        terms.append((placeholder, text[span.start : span.end]))
        cursor = span.end

    protected_parts.append(text[cursor:])
    return ProtectedText(text="".join(protected_parts), terms=tuple(terms))


def special_term_spans(text: str, *, names: bool = True) -> list[ProtectedSpan]:
    spans: list[ProtectedSpan] = []
    # Token underscores must not hide word boundaries next to inline markup.
    # Keep offsets identical so detected terms still refer to the original text.
    plain = TAG_TOKEN_PATTERN.sub(lambda match: " " * len(match.group(0)), text)
    # A protected token stands for a term, so what is glued to it belongs to that word: `__…__-optimized` is the
    # suffix of `SEO-optimized`, not an option (#465).
    plain = PROTECTED_TOKEN_PATTERN.sub(lambda match: "x" * len(match.group(0)), plain)
    for pattern in SPECIAL_TERM_PATTERNS if names else STRUCTURAL_TERM_PATTERNS:
        searchable = text if pattern in (TAG_TOKEN_PATTERN, PROTECTED_TOKEN_PATTERN) else plain
        for match in pattern.finditer(searchable):
            span = _clean_match_span(text, match.start(), match.end())
            if span is None or _overlaps_any(span, spans) or _suffix_after_marker(pattern, text, span):
                continue
            spans.append(span)
    return sorted(spans, key=lambda span: span.start)


def _suffix_after_marker(pattern: re.Pattern[str], text: str, span: ProtectedSpan) -> bool:
    """`<em>SEO</em>-optimized`: a single-dash word glued to a marker is the end of that word, not an option."""
    if pattern is not OPTION_PATTERN or text.startswith("--", span.start):
        return False
    window = max(0, span.start - len("__AYVU_PROTECTED_000000__"))
    return any(match.end() == span.start for match in ORDERED_PLACEHOLDER_PATTERN.finditer(text, window, span.start))


def _clean_match_span(text: str, start: int, end: int) -> ProtectedSpan | None:
    while start < end and text[start].isspace():
        start += 1
    while start < end and text[end - 1] in ".,;:!?":
        end -= 1
    while (
        start < end
        and text[end - 1] in ")]}"
        and _has_unmatched_closer(text[start:end], text[end - 1])
    ):
        end -= 1
    if start >= end:
        return None
    return ProtectedSpan(start=start, end=end)


def _has_unmatched_closer(value: str, closer: str) -> bool:
    opener = {")": "(", "]": "[", "}": "{"}[closer]
    return value.count(closer) > value.count(opener)


def _overlaps_any(candidate: ProtectedSpan, spans: list[ProtectedSpan]) -> bool:
    return any(candidate.start < span.end and candidate.end > span.start for span in spans)


def _protected_placeholder(index: int) -> str:
    return f"{PROTECTED_PLACEHOLDER_PREFIX}{index}{PROTECTED_PLACEHOLDER_SUFFIX}"
