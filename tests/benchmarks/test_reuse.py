"""``--reuse``: an earlier answer is taken only under the same identity, text and glossary, and only when it passed."""
from __future__ import annotations

import json

import pytest

from benchmarks.harness.corpus import load_corpus
from benchmarks.harness.reuse import EarlierModel, ReuseError, find, load_earlier, reuser
from benchmarks.harness.sources import FakeSource
from tests.benchmarks.bench_support import CORPUS, isolated, run  # noqa: F401

HAIKU = "anthropic:claude-haiku-5-5"
IDENTITY = {"spec": HAIKU, "producer": {"provider": "anthropic", "model": "declared:claude-haiku-5-5",
                                        "adapter": "anthropic_messages@1", "pipeline": "llm_core@1"},
            "prompt_revision": 1, "prompt_digest": "d" * 64,
            "generation_parameters": [["anthropic_effort", "string", "low"], ["batch_max_units", "integer", 16]]}


def _earlier(corpus, *, identity=IDENTITY, status="translated", strict=True, request=None, glossary=None):
    segment = corpus.segments[0]
    record = {"segment_id": segment.id, "kind": segment.kind, "status": status, "strict_pass": strict, "calls": 1,
              "latency_ms": 900.0, "input_tokens": 300, "output_tokens": 40, "cost_micro_usd": 50,
              "output_text": "Uma tradução.", "raw_text": "Uma tradução.", "chrf": 1.0, "glossary_final": None}
    return EarlierModel("old12345", HAIKU, identity, {segment.id: record},
                        {segment.id: request or segment.request_sha256}, glossary or corpus.glossary_sha256)


def _find(corpus, earlier, identity=IDENTITY, label=HAIKU):
    return find([earlier], label, identity, corpus.segments[0], corpus, full=True)


def test_an_answer_under_the_same_identity_text_and_glossary_is_reused_and_rescored():
    corpus = load_corpus(CORPUS)
    result = reuser([_earlier(corpus)], HAIKU, IDENTITY, corpus)(corpus.segments[0])
    assert result.reused_from == "old12345" and result.status == "translated" and result.cost_micro_usd == 50
    assert result.chrf != 1.0 and result.reference == corpus.segments[0].reference  # scored again, never trusted


@pytest.mark.parametrize("change", [
    {"producer": {**IDENTITY["producer"], "model": "llama3.2:3b@other-digest"}},
    {"prompt_revision": 2},
    {"prompt_digest": "e" * 64},
    {"generation_parameters": [["anthropic_effort", "string", "high"], ["batch_max_units", "integer", 16]]},
])
def test_a_changed_identity_sends_the_segment_again(change):
    corpus = load_corpus(CORPUS)
    assert _find(corpus, _earlier(corpus), {**IDENTITY, **change}) is None
    assert _find(corpus, _earlier(corpus), IDENTITY, label="anthropic:claude-sonnet-5-5") is None


def test_batching_bounds_alone_do_not_change_a_one_segment_request():
    corpus = load_corpus(CORPUS)
    bounds = {"generation_parameters": [["anthropic_effort", "string", "low"], ["batch_max_units", "integer", 8]]}
    assert _find(corpus, _earlier(corpus), {**IDENTITY, **bounds}) is not None


@pytest.mark.parametrize("earlier", [
    {"status": "failed", "strict": False}, {"strict": False}, {"status": "cost_cap", "strict": None},
    {"request": "0" * 64}, {"glossary": "1" * 64},
])
def test_a_failed_unchecked_or_changed_answer_is_sent_again(earlier):
    corpus = load_corpus(CORPUS)
    assert _find(corpus, _earlier(corpus, **earlier)) is None


def test_a_dry_run_match_needs_no_producer_but_still_the_prompt():
    corpus = load_corpus(CORPUS)
    prompt_only = {"prompt_revision": 1, "prompt_digest": "d" * 64}
    assert find([_earlier(corpus)], HAIKU, prompt_only, corpus.segments[0], corpus, full=False) is not None
    assert find([_earlier(corpus)], HAIKU, {**prompt_only, "prompt_digest": "x"}, corpus.segments[0], corpus,
                full=False) is None


def _v1_report(path, corpus, sha256, commit="abc123"):
    segment = corpus.segments[0]
    data = {"schema": "ayvu-provider-evaluation", "version": 1, "run": {"run_id": "v1run", "ayvu_commit": commit},
            "corpus": {"sha256": sha256},
            "models": [{"identity": IDENTITY, "segments": [
                {"segment_id": segment.id, "kind": segment.kind, "status": "translated", "strict_pass": True,
                 "calls": 1, "output_text": "Uma tradução.", "raw_text": "Uma tradução.", "cost_micro_usd": 7}]}]}
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _history(commit, repository_path):
    return {("abc123", "benchmarks/corpus/manifest.json"): (CORPUS / "manifest.json").read_bytes(),
            ("abc123", "benchmarks/corpus/terms.json"): (CORPUS / "terms.json").read_bytes()}.get((commit, repository_path))


def test_a_version_1_report_is_verified_against_its_corpus_at_its_commit(tmp_path):
    corpus = load_corpus(CORPUS)
    [model], note = load_earlier(_v1_report(tmp_path / "v1.json", corpus, corpus.sha256), _history)
    assert note is None and model.requests[corpus.segments[0].id] == corpus.segments[0].request_sha256
    assert _find(corpus, model) is not None


@pytest.mark.parametrize(("sha256", "commit"), [("f" * 64, "abc123"), (None, "unknown"), (None, "gone")])
def test_a_version_1_report_whose_corpus_cannot_be_verified_reuses_nothing(tmp_path, sha256, commit):
    corpus = load_corpus(CORPUS)
    report = _v1_report(tmp_path / "v1.json", corpus, sha256 or corpus.sha256, commit)
    [model], note = load_earlier(report, _history)
    assert model.requests == {} and "nothing of it is reused" in note
    assert _find(corpus, model) is None


def test_a_file_that_is_not_a_report_is_refused(tmp_path):
    (tmp_path / "other.json").write_text('{"schema": "something-else"}', encoding="utf-8")
    with pytest.raises(ReuseError, match="not a results file"):
        load_earlier(tmp_path / "other.json", _history)
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    with pytest.raises(ReuseError, match="could not be read"):
        load_earlier(tmp_path / "broken.json", _history)


def _breaks_tec_02(text):
    return text.replace("__AYVU_PROTECTED_1__", "") if "The settings live in" in text else text


def test_a_second_run_sends_only_what_the_first_did_not_translate_and_splits_the_cost(isolated):
    first_source = FakeSource(translate=_breaks_tec_02)
    first = run(isolated, "--fake", "--out", str(isolated / "first"), "--models", HAIKU, fake_source=lambda: first_source)
    assert first.code == 0, first.text
    [earlier] = (isolated / "first").glob("*-fake.json")
    [first_model] = json.loads(earlier.read_text(encoding="utf-8"))["models"]
    # tec-02 lost a protected part: recovered around it, so translated, but its first answer failed the check.
    failed = [item["segment_id"] for item in first_model["segments"]
              if item["status"] != "translated" or not item["strict_pass"]]
    assert failed == ["tec-02"] and first_model["segments"][0]["request_sha256"]

    source = FakeSource()
    second = run(isolated, "--fake", "--reuse", str(earlier), "--models", HAIKU, "ollama:qwen3:8b",
                 fake_source=lambda: source)
    assert second.code == 0, second.text
    haiku, qwen = second.data()["models"]
    reused = [item for item in haiku["segments"] if item["reused_from"]]
    assert len(reused) == 36 - len(failed) and {item["segment_id"] for item in haiku["segments"]
                                                 if not item["reused_from"]} == set(failed)
    assert source.models[0].requests == 1 and source.models[1].requests == 36  # only tec-02 went out again
    summary = haiku["summary"]
    assert summary["reused"] == len(reused) and summary["reused_cost_micro_usd"] == sum(
        item["cost_micro_usd"] for item in reused)
    assert summary["cost_micro_usd"] == sum(item["cost_micro_usd"] for item in haiku["segments"] if not item["reused_from"])
    assert qwen["summary"]["reused"] == 0
    markdown = [path for path in second.reports() if path.name.endswith("-fake.md")][0].read_text(encoding="utf-8")
    run_id = json.loads(earlier.read_text(encoding="utf-8"))["run"]["run_id"]
    assert f"| lit-01 | prose | translated, reused from {run_id} |" in markdown
