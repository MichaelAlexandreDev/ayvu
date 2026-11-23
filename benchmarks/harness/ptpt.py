"""European Portuguese markers in a translation meant for Brazil: a small, documented list, counted per model.

The corpus asks for Brazilian Portuguese, and Ayvu sends the target ``pt``; a model may still write the
European variant. This is a cheap signal, not a classifier. Every pattern is a whole-word match, ignoring case.

- **Strong** markers are words or constructions a Brazilian text practically never uses: ``facto`` (Brazil:
  ``fato``; the Latin ``de facto`` and ``ipso facto`` are not counted), ``ecrã``, ``utilizador``, ``telemóvel``,
  ``autocarro``, ``pequeno-almoço``, ``casa de banho``, ``contacto``, the progressive ``estar a`` + infinitive
  (``estava a ler``; ``estar a par`` is Brazilian too and is not counted), and contracted clitics such as
  ``deu-mo`` or ``disse-lho``.
- **Weak** markers are European usage that formal or literary Brazilian writing also has: ``podes`` (``tu``
  appears in Brazilian dialogue and in older translations) and an enclitic ``-me`` or ``-te`` after a verb
  (``diga-me``, ``dizer-me``, ``disse-te``; a reviewed Brazilian reference of this corpus has ``Chamem-me``).
  They are counted apart, and only a difference between models means anything.

Words left out on purpose, because Brazil uses them with another sense: ``comboio`` (a convoy), ``equipa``
(the verb ``equipar``), ``rapariga`` (old Brazilian prose), ``-se`` and ``-lhe`` enclisis (normal in written
Brazilian Portuguese), and pre-1990 spellings such as ``acção`` (no current text of either variant uses them).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

_WORD = r"(?<![\w-])"
_END = r"(?![\w-])"
_VERB_TO_BE = r"(?:estou|estás|está|estamos|estão|estava|estavas|estávamos|estavam|esteve|estive|estiveram|estar)"


@dataclass(frozen=True)
class Marker:
    name: str
    strong: bool
    pattern: re.Pattern[str]


def _marker(name: str, strong: bool, pattern: str) -> Marker:
    return Marker(name, strong, re.compile(pattern, re.IGNORECASE))


MARKERS = (
    _marker("facto", True, rf"(?<!\bde )(?<!\bipso ){_WORD}factos?{_END}"),
    _marker("ecrã", True, rf"{_WORD}ecrãs?{_END}"),
    _marker("utilizador", True, rf"{_WORD}utilizador(?:es|a|as)?{_END}"),
    _marker("telemóvel", True, rf"{_WORD}telemóve(?:l|is){_END}"),
    _marker("autocarro", True, rf"{_WORD}autocarros?{_END}"),
    _marker("pequeno-almoço", True, rf"{_WORD}pequenos?-almoços?{_END}"),
    _marker("casa de banho", True, rf"{_WORD}casas? de banho{_END}"),
    _marker("contacto", True, rf"{_WORD}contactos?{_END}"),
    _marker("estar a + infinitive", True, rf"{_WORD}{_VERB_TO_BE}\s+a\s+(?!par{_END})(?:\w+(?:ar|er|ir)|pôr){_END}"),
    _marker("contracted clitic", True, rf"{_WORD}\w{{2,}}-(?:mo|ma|mos|mas|to|ta|tos|tas|lho|lha|lhos|lhas){_END}"),
    _marker("podes", False, rf"{_WORD}podes{_END}"),
    _marker("enclitic -me/-te", False, rf"{_WORD}\w{{2,}}-(?:me|te){_END}"),
)


def markers_in(text: str) -> Counter:
    """How many times each marker occurs in one text."""
    found: Counter = Counter()
    for marker in MARKERS:
        count = len(marker.pattern.findall(text or ""))
        if count:
            found[marker.name] = count
    return found


@dataclass(frozen=True)
class MarkerCount:
    strong: int
    weak: int
    segments_with_strong: int
    by_marker: dict[str, int]


def count_markers(texts: list[str]) -> MarkerCount:
    """Over one model's translated outputs."""
    total: Counter = Counter()
    with_strong = 0
    strong_names = {marker.name for marker in MARKERS if marker.strong}
    for text in texts:
        found = markers_in(text)
        total.update(found)
        with_strong += any(name in strong_names for name in found)
    strong = sum(count for name, count in total.items() if name in strong_names)
    return MarkerCount(strong, sum(total.values()) - strong, with_strong, dict(sorted(total.items())))
