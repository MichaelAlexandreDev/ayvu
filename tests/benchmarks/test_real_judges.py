"""A judge under ``--real``, through Ayvu's composition over the fake remote transport only (``tests/support``).

A judge is a second fake remote provider. Without its consent the run is refused before any request; with it,
the judge's review goes only to its declared host, through Ayvu's LLM review, and the report records it.
"""
from __future__ import annotations

import json

import pytest

from ayvu.preferences.model import MODEL_TRANSLATORS
from ayvu.provenance import valid_observed_model_name
from benchmarks.harness import cli
from tests.benchmarks.bench_support import isolated, run  # noqa: F401
from tests.support.remote_fakes import HOST, MODEL, FakeRemoteAdapter, fake_remote, translated, wire  # noqa: F401

REMOTE = f"fake_remote:{MODEL}"
JUDGE = f"fake_judge:{MODEL}"


class FakeJudgeAdapter(FakeRemoteAdapter):
    ADAPTER_ID = "fake_judge"


@pytest.fixture
def fake_judge_provider(monkeypatch, fake_remote):
    from ayvu.composition.builders import remote

    monkeypatch.setitem(remote.REMOTE_ADAPTERS, FakeJudgeAdapter.ADAPTER_ID, FakeJudgeAdapter())
    monkeypatch.setitem(MODEL_TRANSLATORS, FakeJudgeAdapter.ADAPTER_ID, valid_observed_model_name)
    return FakeJudgeAdapter


def _answer(body):
    """The wire's model: translations for the core's schema, a ``fluency/minor`` review for the review schema."""
    if not isinstance(body, dict) or "user" not in body:
        return {"ok": True}
    user = json.loads(body["user"])
    if "items" in user:
        reviews = [{"id": item["id"], "finding": "fluency", "severity": "minor", "suggested_text": None,
                    "reason": "awkward"} for item in user["items"]]
        return {"output": json.dumps({"reviews": reviews})}
    return {"output": json.dumps({"translations": [{"id": item["id"], "text": translated(item["text"])}
                                                   for item in user["segments"]]})}


def test_a_judge_without_consent_is_refused_before_any_request(isolated, fake_judge_provider, wire):
    outcome = run(isolated, "--real", "--network-policy", "remote", "--consent-remote", "fake_remote",
                  "--models", REMOTE, "--judges", JUDGE)
    assert outcome.code == cli.EXIT_REFUSED
    assert "--consent-remote fake_judge" in outcome.text and "detail: remote_consent_refused" in outcome.text
    assert wire.requests == [] and outcome.reports() == []


def test_a_consented_judge_reviews_through_ayvus_review_and_is_recorded(isolated, fake_judge_provider, wire):
    wire.answer = _answer
    outcome = run(isolated, "--real", "--network-policy", "remote", "--consent-remote", "fake_remote",
                  "--consent-remote", "fake_judge", "--segments", "lit-01", "lit-02", "--models", REMOTE,
                  "--judges", JUDGE)
    assert outcome.code == 0, outcome.text
    assert {item["url"] for item in wire.requests} == {f"https://{HOST}/v1/translate"}
    reviews = [item for item in wire.requests if "items" in json.loads(item["body"]["user"])]
    assert len(reviews) == 1  # both segments in one review batch
    for name in ("fake_remote", "fake_judge", "lit-01", "lit-02"):
        assert name not in reviews[0]["body"]["user"] + reviews[0]["body"]["system"]
    data = outcome.data()
    [judge] = data["judges"]
    assert judge["identity"]["producer"]["provider"] == "fake_remote"  # the adapter's own producer, as served
    assert judge["identity"]["consent"]["provider"] == "fake_judge" and judge["identity"]["prompt_revision"] == 1
    assert [item["finding"] for item in data["judgements"]] == ["fluency", "fluency"]
    assert data["mqm"][REMOTE]["severities"]["minor"] == 2
