"""The approved work profile in a translation (#418): which binding carries it, the plan's fingerprint and the cache.

Without an approved profile no profile is identity. Since #419 every LLM run has a style, the balanced one when the
reader never chose, so its fingerprint is no longer main's (pinned below, deliberately). A changed profile translates
again; the same profile reuses the cache. The rich runtime runs with real project, artifact, provenance and v2 cache
stores; only the model is fake.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from ayvu.composition.builders import translate_project as composition
from ayvu.composition.builders.llm import LlmBinding
from ayvu.composition.builders.ollama import OllamaPreflight
from ayvu.composition.builders.work_profile import with_book_profile
from ayvu.kernel import LanguagePair, TranslationOptions
from ayvu.projects.work_profile_store import WorkProfileStore
from ayvu.providers.anthropic.adapter import AnthropicAdapter
from ayvu.providers.llm import DEFAULT_PROMPT, LlmSettings
from ayvu.translation import PreflightError
from tests.composition.test_llm_binding_identity import llm_plan
from tests.composition.test_llm_rich_runtime import translate
from tests.support.cli_translate_project_support import _book
from tests.support.llm_fakes import LLM_PRODUCER, FakeModel, fake_snapshot
from tests.support.work_profile_fakes import work_profile

# The fingerprints on main (b714ab9), before #418: one unit per request and a chapter's batches.
MAIN_FINGERPRINTS = {
    ("default", None): "sha256:9e2af4f555239982e6084dd3e20262bc84e23ffc2569284b90a71aa1beb3e8d4",
    ("default", "chapter"): "sha256:8011803e3fdd2274d31b4542d44598cba13fec0f955fbe768fd59bb285759660",
    ("anthropic", None): "sha256:d27985419b0b851635f64dcda4982ed40a6c8d01d0229a9a25320308fb819161",
    ("anthropic", "chapter"): "sha256:3385e73053ec13b24c24e3179937fb21bffed59d7ec7028ecf5ac1951da96822",
}
# The same runs since #419, with the balanced style of a reader who never chose: prompt v3 and translation_style,
# and since #444, #464 and #450 the protection revisions 2 and 3 and the chunking revision 2, which deliberately
# changed every fingerprint each time.
STYLE_FINGERPRINTS = {
    ("default", None): "sha256:fa21e5fcc895fac221aa431ab07caa3e5235a891c03dca18433158bb644a97cd",
    ("default", "chapter"): "sha256:5dc12e680f26789414170f25edbff01a624173141eb30d2d1bcad3a0d6b3df65",
    ("anthropic", None): "sha256:b844a9674f136b4b61775ac8fbeb2e68cd1ab39d4083ac899ee2bfd5c9aa693c",
    ("anthropic", "chapter"): "sha256:f43be4656c5aabbcaf3fe61859e8be2ad5dea5c8a7ef3286df11ec329b4f6537",
}
BOOK = "c" * 64


def binding(settings=LlmSettings(), model=FakeModel) -> LlmBinding:
    return LlmBinding(model, LLM_PRODUCER, fake_snapshot, clock=composition._utc_now, settings=settings)


def settings_of(name: str) -> LlmSettings:
    return LlmSettings() if name == "default" else AnthropicAdapter().llm_settings({})


@pytest.mark.parametrize("name,scope", sorted(MAIN_FINGERPRINTS, key=str))
def test_without_a_profile_the_fingerprint_is_the_balanced_style_s_and_with_one_it_moves(name, scope):
    plain = binding(settings_of(name)).with_batch_scope(scope)
    assert plain.with_work_profile(None) is plain
    # Deliberate (#419): the default style changes the prompt, so main's cache entries are not reused.
    assert llm_plan(plain.settings).semantic_fingerprint == STYLE_FINGERPRINTS[(name, scope)]
    assert STYLE_FINGERPRINTS[(name, scope)] != MAIN_FINGERPRINTS[(name, scope)]
    profiled = plain.with_work_profile(work_profile())
    assert llm_plan(profiled.settings).semantic_fingerprint != STYLE_FINGERPRINTS[(name, scope)]
    assert (llm_plan(profiled.settings).semantic_fingerprint
            != llm_plan(plain.with_work_profile(work_profile(notes="")).settings).semantic_fingerprint)
    assert (llm_plan(profiled.settings).semantic_fingerprint
            == llm_plan(plain.with_work_profile(work_profile()).settings).semantic_fingerprint)
    assert profiled.producer == plain.producer and profiled.settings.batch_scope == scope


@dataclass
class Book:
    processing_dir: Path
    source_sha256: str | None = BOOK
    options: TranslationOptions = TranslationOptions(language_pair=LanguagePair("en", "pt"))


def approved(tmp_path, book=BOOK, target="pt", profile=None):
    store = WorkProfileStore(tmp_path / "processing")
    store.save_draft(book, target, profile or work_profile(), "model")
    store.approve(book, target)


def prepared() -> OllamaPreflight:
    return OllamaPreflight(None, binding(), None, None)


def test_only_an_approved_profile_of_this_book_and_language_reaches_the_binding(tmp_path):
    book = Book(tmp_path / "processing")
    assert with_book_profile(prepared(), book).binding.settings.work_profile is None
    WorkProfileStore(tmp_path / "processing").save_draft(BOOK, "pt", work_profile(), "model")
    assert with_book_profile(prepared(), book).binding.settings.work_profile is None  # a draft is never sent
    approved(tmp_path, book="d" * 64)
    approved(tmp_path, target="es")
    assert with_book_profile(prepared(), book).binding.settings.work_profile is None
    approved(tmp_path)
    bound = with_book_profile(prepared(), book).binding
    assert bound.settings.work_profile == work_profile() and bound.settings.prompt is DEFAULT_PROMPT


def test_libretranslate_a_run_without_a_project_and_a_bare_object_are_unchanged(tmp_path):
    approved(tmp_path)
    libre = SimpleNamespace(translator=object(), glossary=None)
    assert with_book_profile(libre, Book(tmp_path / "processing")) is libre
    for book in (Book(None), Book(tmp_path / "processing", None), SimpleNamespace()):
        assert with_book_profile(prepared(), book).binding.settings.work_profile is None
    assert with_book_profile("prepared", SimpleNamespace()) == "prepared"


def test_an_unreadable_profile_stops_the_run_before_any_request(tmp_path):
    approved(tmp_path)
    (tmp_path / "processing" / "work-profiles" / f"{BOOK}.pt.json").write_text("{")
    with pytest.raises(PreflightError) as caught:
        with_book_profile(prepared(), Book(tmp_path / "processing"))
    assert caught.value.detail == "invalid_work_profile_file" and "--clear" in caught.value.next_step


def test_every_request_of_the_book_carries_the_profile_and_the_cache_follows_it(tmp_path):
    source = _book(tmp_path / "book.epub")
    first = FakeModel()
    profiled = LlmSettings().with_work_profile(work_profile())
    result, _ = translate(tmp_path, source, first, "one.epub", settings=profiled)
    assert result.failure is None and first.requests
    assert all(json.loads(request.user)["work_profile"] == work_profile().to_mapping()
               and request.system == DEFAULT_PROMPT.system for request in first.requests)

    same = FakeModel()
    translate(tmp_path, source, same, "two.epub", settings=LlmSettings().with_work_profile(work_profile()))
    assert same.requests == []  # the same profile: every segment comes from the cache

    changed = FakeModel()
    translate(tmp_path, source, changed, "three.epub",
              settings=LlmSettings().with_work_profile(work_profile(dialogue_convention="quotes")))
    assert len(changed.requests) == len(first.requests)
    assert all(json.loads(request.user)["work_profile"]["dialogue_convention"] == "quotes"
               for request in changed.requests)

    plain = FakeModel()
    translate(tmp_path, source, plain, "four.epub")
    assert len(plain.requests) == len(first.requests)
    assert all("work_profile" not in json.loads(request.user) and request.system == DEFAULT_PROMPT.system
               for request in plain.requests)


def test_a_dry_run_estimates_the_requests_with_the_approved_profile(tmp_path):
    from ayvu.composition.builders.usage import DryRunEstimate
    from ayvu.composition.builders.work_profile import dry_run_profile
    from ayvu.projects.store import source_digest

    source = _book(tmp_path / "book.epub")
    book = SimpleNamespace(processing_dir=tmp_path / "processing", epub_path=source,
                           options=TranslationOptions(language_pair=LanguagePair("en", "pt")))
    assert dry_run_profile(book) is None and dry_run_profile(SimpleNamespace(processing_dir=None)) is None
    approved(tmp_path, book=source_digest(source)[1])
    assert dry_run_profile(book) == work_profile()

    def estimate(profile):
        dry = DryRunEstimate("ollama", "model", None, None, "en", "pt", work_profile=profile)
        dry.add("Hello reader.")
        return dry.summary()

    assert estimate(work_profile()).input_tokens > estimate(None).input_tokens
