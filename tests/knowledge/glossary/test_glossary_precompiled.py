"""Compatibility and compilation behavior for synthetic glossary rules."""
import pickle
import random
import re
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict, replace

from ayvu.knowledge.glossary.rules import (
    Glossary, GlossaryApplication, GlossaryEntry, GlossaryUsage, effective_glossary_reference,
)


def old_apply(glossary, text):
    """Frozen matching algorithm from #456, including final-output checks."""
    entries = sorted(glossary.entries, key=lambda entry: len(entry.term), reverse=True)
    usage = GlossaryUsage()
    occupied = bytearray(len(text))
    replacements = []
    for entry in entries:
        if not entry.term or entry.replacement is None:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(entry.term)}(?!\w)", 0 if entry.case_sensitive else re.IGNORECASE)
        position = 0
        while match := pattern.search(text, position):
            start, end = match.span()
            if any(occupied[start:end]):
                position = start + 1
                continue
            position = end
            occupied[start:end] = b"\1" * (end - start)
            original, replacement = match.group(0), entry.replacement
            if original.isupper():
                replacement = replacement.upper()
            elif original[:1].isupper() and original[1:].islower():
                replacement = replacement[:1].upper() + replacement[1:]
            replacements.append((start, end, replacement))
            usage.record_applied(entry.term, 1)
    pieces, cursor = [], 0
    for start, end, replacement in sorted(replacements):
        pieces.extend((text[cursor:start], replacement))
        cursor = end
    result = "".join((*pieces, text[cursor:]))
    for entry in entries:
        if entry.required_output is not None:
            pattern = re.compile(rf"(?<!\w){re.escape(entry.required_output)}(?!\w)", 0 if entry.case_sensitive else re.IGNORECASE)
            usage.record_required_present(entry.term, len(pattern.findall(result)))
        if entry.rule == "forbidden":
            pattern = re.compile(rf"(?<!\w){re.escape(entry.term)}(?!\w)", 0 if entry.case_sensitive else re.IGNORECASE)
            usage.record_forbidden_found(entry.term, len(pattern.findall(result)))
    return GlossaryApplication(result, usage)


def test_random_equivalence_and_reuse(monkeypatch):
    rng = random.Random(457)
    original_compile = re.compile
    calls = 0

    def count_compile(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original_compile(*args, **kwargs)

    for _ in range(40):
        terms = rng.sample(["cat", "CAT", "dog", "New York", "York", "a+a", "é", "a b"], 5)
        entries = [GlossaryEntry(term, rule, rng.choice(["dog", "", "New York"]) if rule == "translate" else None,
                                 rng.choice([True, False]), True)
                   for term, rule in ((t, rng.choice(["translate", "preserve", "forbidden"])) for t in terms)]
        glossary = Glossary(entries)
        texts = [" ".join(rng.choices(terms + ["CAT", "_cat", "!", "dog"], k=15)) for _ in range(4)]
        expected = [old_apply(glossary, text) for text in texts]
        with monkeypatch.context() as patch:
            patch.setattr(re, "compile", count_compile)
            assert glossary.apply_with_usage(texts[0]) == expected[0]
            warmed = calls
            assert [glossary.apply_with_usage(text) for text in texts] == expected
            assert calls == warmed


def test_patterns_are_compiled_once_per_glossary_and_stay_out_of_its_identity(monkeypatch):
    glossary = Glossary([GlossaryEntry(f"term{i}", "translate", f"out{i}", required=True) for i in range(1000)])
    before = (repr(glossary), hash(glossary), asdict(glossary), effective_glossary_reference(glossary))
    original_compile = re.compile
    calls = []

    def count_compile(*args, **kwargs):
        calls.append(args)
        return original_compile(*args, **kwargs)

    monkeypatch.setattr(re, "compile", count_compile)
    glossary.apply("term1")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(glossary.apply_with_usage, ["term1 term5"] * 32))
    assert len(calls) == 2000
    glossary.scan_output("out1")
    glossary.forbidden_terms_in("term1")
    assert len(calls) == 2000
    assert (repr(glossary), hash(glossary), asdict(glossary), effective_glossary_reference(glossary)) == before
    assert deepcopy(glossary) == pickle.loads(pickle.dumps(glossary)) == glossary
    copy = replace(glossary)
    assert copy == glossary and hash(copy) == hash(glossary)
    copy.apply("term1")
    assert len(calls) == 4000
