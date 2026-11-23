"""The shipped corpus keeps its licence, size and reference rules, and segments go through Ayvu's HTML rules."""
from __future__ import annotations

import hashlib

import pytest

from ayvu.knowledge.glossary import load_glossary
from benchmarks.harness.corpus import (
    KINDS, PUBLIC_DOMAIN_DEATH_BEFORE, CorpusError, load_corpus, restored_html, visible_text,
)
from tests.benchmarks.bench_support import CORPUS, authored, write_corpus


def test_the_corpus_has_thirty_six_segments_of_every_kind_and_ten_reviewed_references():
    corpus = load_corpus(CORPUS)
    assert len(corpus.segments) == 36 and corpus.total_segments == 36
    assert {segment.kind for segment in corpus.segments} == set(KINDS)
    assert len(corpus.references) == 10 and corpus.draft_references == 0
    assert {segment.kind for segment in corpus.references} == set(KINDS) - {"paragraph"}  # MQM needs no reference
    assert (corpus.source, corpus.target, corpus.target_variant) == ("en", "pt", "pt-BR")


def test_every_public_domain_segment_cites_a_work_whose_author_died_before_1956():
    corpus = load_corpus(CORPUS)
    public = [segment for segment in corpus.segments if segment.licence == "public-domain"]
    assert len(public) == 24
    for segment in public:
        assert segment.kind in ("prose", "dialogue", "paragraph")
        assert segment.work.death_year < PUBLIC_DOMAIN_DEATH_BEFORE
        assert segment.work.url.startswith("https://") and segment.work.title and segment.work.author
    authored_segments = [segment for segment in corpus.segments if segment.licence == "project-authored"]
    assert {segment.kind for segment in authored_segments} == {"technical", "markup"}
    assert all(segment.work is None for segment in authored_segments)


def test_no_distributor_licence_or_trademark_text_is_stored():
    text = (CORPUS / "manifest.json").read_text(encoding="utf-8")
    corpus = load_corpus(CORPUS)
    assert all("gutenberg" not in (segment.html + (segment.reference or "")).lower() for segment in corpus.segments)
    assert "START OF THE PROJECT" not in text and "www.gutenberg.org/license" not in text


def test_the_corpus_glossary_is_an_ayvu_glossary_with_required_and_forbidden_terms():
    corpus = load_corpus(CORPUS)
    rules = {entry.rule for entry in load_glossary(corpus.glossary_path).entries}
    assert rules == {"preserve", "translate", "forbidden"}
    assert any(entry.required for entry in corpus.glossary.entries)
    checked = [segment for segment in corpus.segments if segment.has_glossary_checks]
    assert len(checked) >= 4 and any(segment.forbidden for segment in checked)


def test_the_corpus_identity_is_the_hash_of_its_manifest_and_glossary():
    corpus = load_corpus(CORPUS)
    expected = hashlib.sha256((CORPUS / "manifest.json").read_bytes() + b"\0" + (CORPUS / "terms.json").read_bytes())
    assert corpus.sha256 == expected.hexdigest()
    assert corpus.glossary_sha256 == hashlib.sha256((CORPUS / "terms.json").read_bytes()).hexdigest()


def test_six_long_public_domain_paragraphs_need_no_reference():
    paragraphs = [segment for segment in load_corpus(CORPUS).segments if segment.kind == "paragraph"]
    assert [segment.id for segment in paragraphs] == [f"par-0{index}" for index in range(1, 7)]
    for segment in paragraphs:
        assert segment.licence == "public-domain" and segment.reference is None
        assert 110 <= segment.words <= 180 and segment.work.death_year < PUBLIC_DOMAIN_DEATH_BEFORE
    assert sum('"' in segment.source_text for segment in paragraphs) >= 4  # dialogue or quoted speech
    assert any(segment.has_glossary_checks for segment in paragraphs)


def test_a_selection_keeps_corpus_order_and_refuses_an_unknown_id():
    corpus = load_corpus(CORPUS)
    chosen = corpus.select(["mkp-01", "lit-02"])
    assert [segment.id for segment in chosen.segments] == ["lit-02", "mkp-01"]
    assert chosen.sha256 == corpus.sha256 and chosen.total_segments == 36
    assert corpus.select(None) is corpus
    with pytest.raises(CorpusError, match="unknown segment id: nope"):
        corpus.select(["lit-02", "nope"])


def test_a_request_is_identified_by_the_hash_of_the_text_a_provider_receives():
    [segment] = [item for item in load_corpus(CORPUS).segments if item.id == "tec-06"]
    assert segment.request_sha256 == hashlib.sha256(segment.request_text.encode("utf-8")).hexdigest()


def test_markup_becomes_tag_tokens_and_comes_back_by_ayvus_html_rules():
    [segment] = [item for item in load_corpus(CORPUS).segments if item.id == "mkp-02"]
    assert segment.template == ("The __AYVU_TAG_0__online library__AYVU_TAG_1__ keeps thousands of books that "
                                "anyone may read for free.")
    assert "__AYVU_PROTECTED_0__" in segment.request_text and "<a" not in segment.request_text
    translated = segment.template.replace("online library", "biblioteca on-line")
    html = restored_html(segment, translated)
    assert html.startswith('<p>The <a href="https://example.org/library">biblioteca on-line</a>')
    assert visible_text(html).startswith("The biblioteca on-line keeps")


def test_code_and_urls_are_protected_before_any_provider_sees_them():
    [segment] = [item for item in load_corpus(CORPUS).segments if item.id == "tec-06"]
    assert "https://example.org/ayvu.git" not in segment.request_text
    assert "__AYVU_PROTECTED_0__" in segment.request_text


@pytest.mark.parametrize(("change", "message"), [
    ({"licence": "public-domain", "work": {"title": "T", "author": "A", "death_year": 1960, "url": "https://x.test"}},
     "died before 1956"),
    ({"licence": "public-domain", "work": {"title": "T", "author": "A", "death_year": 1900, "url": "http://x.test"}},
     "https"),
    ({"html": "<p>One.</p><p>Two.</p>"}, "exactly one translatable run"),
    ({"reference": {"text": "Um.", "status": "approved"}}, "reference"),
    ({"kind": "poetry"}, "kind"),
])
def test_a_segment_that_breaks_a_corpus_rule_is_refused(tmp_path, change, message):
    directory = write_corpus(tmp_path / "corpus", [{**authored("s1", "<p>One.</p>"), **change}])
    with pytest.raises(CorpusError, match=message):
        load_corpus(directory)


def test_segment_ids_are_unique(tmp_path):
    directory = write_corpus(tmp_path / "corpus", [authored("s1", "<p>One.</p>"), authored("s1", "<p>Two.</p>")])
    with pytest.raises(CorpusError, match="unique"):
        load_corpus(directory)
