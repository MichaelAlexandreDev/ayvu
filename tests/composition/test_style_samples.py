"""Composition of the style samples (#419): the book's passages, its approved profile, the dry run, the meter and
the refusals. The model binding is a fake over ``FakeStyleModel``; nothing leaves the process and nothing is saved."""
from __future__ import annotations

import json

import pytest

from ayvu.composition.builders import style_samples
from ayvu.composition.builders import translate_project as composition
from ayvu.composition.builders.llm import LlmBinding
from ayvu.projects.store import source_digest
from ayvu.projects.work_profile_store import WorkProfileStore
from ayvu.translation import BookRefused, PreflightError
from tests.support.cli_translate_project_support import _book
from tests.support.llm_fakes import LLM_PRODUCER, fake_snapshot
from tests.support.style_fakes import DIALOGUE, NARRATIVE, FakeStyleModel
from tests.support.work_profile_fakes import work_profile


def book(tmp_path, paragraphs=(NARRATIVE, *DIALOGUE)):
    return _book(tmp_path / "book.epub", chapter_two="".join(f"<p>{item}</p>" for item in paragraphs))


def request(tmp_path, source, **changes):
    values = dict(epub_path=source, processing_dir=tmp_path / "processing", translator="ollama", model="m:1",
                  source="en", target="pt")
    return style_samples.SamplesRequest(**{**values, **changes})


@pytest.fixture
def model(monkeypatch):
    fake = FakeStyleModel()
    prepared = []

    def binding(name, model_name, sample_request):
        prepared.append(name)
        return LlmBinding(lambda: fake, LLM_PRODUCER, fake_snapshot, clock=composition._utc_now)

    monkeypatch.setattr(style_samples, "model_binding", binding)
    fake.prepared = prepared
    return fake


def test_samples_carry_the_approved_profile_and_their_usage_has_its_own_operation(tmp_path, model):
    source = book(tmp_path)
    store = WorkProfileStore(tmp_path / "processing")
    store.save_draft(source_digest(source)[1], "pt", work_profile(), "model")
    store.approve(source_digest(source)[1], "pt")
    run = style_samples.run_samples(request(tmp_path, source))
    assert run.with_profile and len(run.versions) == 6 and all(version.shown for version in run.versions)
    assert all(json.loads(item.user)["work_profile"] == work_profile().to_mapping() for item in model.translations())
    # One usage record per version and per reviewed item, as translations and ai-review record theirs.
    assert run.usage.run.calls == 6 + 6 and len(model.requests) == 7 and run.usage.provider == "ollama"
    assert [path.name for path in (tmp_path / "processing").iterdir()] == ["work-profiles"]  # nothing else written


def test_a_dry_run_prepares_no_model_and_sends_nothing(tmp_path, model):
    run = style_samples.run_samples(request(tmp_path, book(tmp_path), dry_run=True))
    assert model.requests == [] and model.prepared == []
    assert run.estimate.calls >= 7 and run.worst.calls == run.estimate.calls * 2
    assert run.worst.worst_output_tokens > run.estimate.worst_output_tokens and run.versions == ()


def test_libretranslate_a_missing_model_and_a_book_without_text_are_refused_before_any_request(tmp_path, model):
    source = book(tmp_path)
    for changes, detail in (({"translator": "libretranslate"}, "style_not_llm"), ({"model": None}, "model_missing")):
        with pytest.raises(PreflightError) as caught:
            style_samples.run_samples(request(tmp_path, source, **changes))
        assert caught.value.detail == detail
    empty = _book(tmp_path / "empty.epub", chapter_two="")
    (tmp_path / "x").mkdir()
    with pytest.raises(BookRefused):
        style_samples.run_samples(request(tmp_path / "x", empty, epub_path=empty))
    assert model.requests == []


def test_a_short_book_samples_its_longest_passages(tmp_path, model):
    run = style_samples.run_samples(request(tmp_path, book(tmp_path, ("A short line of text here.",))))
    assert run.passages.short and {version.passage for version in run.versions} <= {0, 1}


def test_ctrl_c_is_reported_with_what_was_spent_and_nothing_else_is_sent(tmp_path, model):
    model.interrupt_after = 2
    run = style_samples.run_samples(request(tmp_path, book(tmp_path)))
    assert run.interrupted and run.versions == () and len(model.requests) == 3
    assert run.usage.run.calls == 2
