"""The style samples (#419): every passage in every style, reviewed, a grave accuracy finding redone once with the
reviewer's reason, and hidden if it stays. Style and fluency never hide; a failed review shows the version
unchecked. Only fake models answer: nothing leaves the process."""
from __future__ import annotations

import json

import pytest

from ayvu.providers.llm import (
    CHECKED, FAILED, HIDDEN, REDO_PROMPTS, REDONE, STYLE_PROMPTS, STYLES, UNCHECKED, LlmCoreError, LlmReviewer,
    LlmSettings, ReviewAnswer, StyleSampler, estimate_samples, hides,
)
from ayvu.providers.ports import DeliveryState
from tests.support.llm_fakes import LLM_PRODUCER
from tests.support.style_fakes import DIALOGUE, NARRATIVE, FakeStyleModel
from tests.support.work_profile_fakes import work_profile

PASSAGES = (NARRATIVE, "\n".join(DIALOGUE))


@pytest.mark.parametrize("finding", ["mistranslation", "omission", "addition", "terminology"])
@pytest.mark.parametrize("severity", ["major", "critical"])
def test_a_grave_accuracy_finding_filters(finding, severity):
    assert hides(ReviewAnswer(finding, severity, None, "why"))


@pytest.mark.parametrize("answer", [
    ReviewAnswer("mistranslation", "minor"), ReviewAnswer("style", "critical"), ReviewAnswer("fluency", "major"),
    ReviewAnswer("none"), None,
])
def test_style_fluency_minor_and_no_findings_never_filter(answer):
    assert not hides(answer)


class Meter:
    """A cost cap that lets ``room`` calls through."""

    def __init__(self, room: int) -> None:
        self.room, self.settled = room, 0

    def reserve(self, input_tokens, max_output_tokens):
        if self.room <= 0:
            return None
        self.room -= 1
        return object()

    def settle(self, reservation, spent):
        self.settled += 1


def sample(model: FakeStyleModel, settings=LlmSettings(), passages=PASSAGES, meter=None, **run):
    reviewer = LlmReviewer(model, LLM_PRODUCER, meter=meter)
    sampler = StyleSampler(model, reviewer, settings, meter=meter)
    try:
        return sampler.run(passages, "en", "pt", **run), sampler
    finally:
        sampler.close()


def statuses(outcome) -> dict:
    return {(version.passage, version.style): version.status for version in outcome.versions}


def test_every_passage_is_translated_in_the_three_styles_and_reviewed_once():
    model = FakeStyleModel()
    outcome, sampler = sample(model)
    assert set(statuses(outcome).values()) == {CHECKED} and len(outcome.versions) == 6
    translations = model.translations()
    assert [request.system for request in translations] == [STYLE_PROMPTS[style].system for style in STYLES] * 2
    assert all("style_note" not in json.loads(request.user) and "reviewer_note" not in json.loads(request.user)
               for request in translations)
    assert len(model.reviews()) == 1 and len(json.loads(model.reviews()[0].user)["items"]) == 6
    assert [version.text.split("|")[0] for version in outcome.versions] == list(STYLES) * 2
    assert len(sampler.calls) == 12 and all(call.delivery is DeliveryState.COMPLETED for call in sampler.calls)
    assert model.closed == 2  # the translator's port and the reviewer's


def test_the_approved_profile_goes_with_every_sample_translation():
    model = FakeStyleModel()
    sample(model, LlmSettings().with_work_profile(work_profile()))
    assert all(json.loads(request.user)["work_profile"] == work_profile().to_mapping()
               for request in model.translations())


def test_a_grave_version_is_redone_once_with_the_reviewer_s_reason_and_shown_when_the_redo_passes():
    def verdict(style, redo, _source):
        return ("omission", "major", "drops the barking dog") if style == "fluente" and not redo else ("none", None, None)

    model = FakeStyleModel(verdict)
    outcome, _sampler = sample(model)
    redos = [request for request in model.translations() if "reviewer_note" in json.loads(request.user)]
    assert len(redos) == 2 and all(request.system == REDO_PROMPTS["fluente"].system for request in redos)
    note = json.loads(redos[0].user)["reviewer_note"]
    assert note["reason"] == "drops the barking dog" and (note["finding"], note["severity"]) == ("omission", "major")
    assert note["earlier_translation"].startswith("fluente|")
    assert statuses(outcome)[(0, "fluente")] == REDONE and statuses(outcome)[(1, "epoca")] == CHECKED
    redone = next(version for version in outcome.versions if version.status == REDONE)
    assert redone.text.startswith("fluente|redo|") and len(model.reviews()) == 2


def test_a_version_that_keeps_a_grave_finding_is_hidden_and_style_findings_never_hide():
    def verdict(style, _redo, source):
        if style == "epoca":
            return ("mistranslation", "critical", "wrong sense")
        return ("style", "critical", "too modern") if style == "fluente" else ("fluency", "major", "awkward")

    outcome, _sampler = sample(FakeStyleModel(verdict))
    assert statuses(outcome) == {(index, style): HIDDEN if style == "epoca" else CHECKED
                                 for index in range(2) for style in STYLES}
    hidden = [version for version in outcome.versions if version.status == HIDDEN]
    assert all(version.text is None and version.failure == "mistranslation_critical" and not version.shown
               for version in hidden)


def test_a_failed_review_shows_the_version_unchecked_with_the_failure():
    outcome, _sampler = sample(FakeStyleModel(fail_reviews=True))
    assert set(statuses(outcome).values()) == {UNCHECKED}
    assert all(version.shown and version.text and version.failure == "provider_output_invalid"
               for version in outcome.versions)


def test_the_cost_cap_stops_before_the_next_request_and_marks_what_it_left():
    model = FakeStyleModel()
    outcome, _sampler = sample(model, meter=Meter(4))
    assert len(model.requests) == 4
    assert [version.status for version in outcome.versions] == [UNCHECKED] * 4 + [FAILED] * 2
    assert {version.failure for version in outcome.versions} == {"cost_budget_reached"}


def test_a_cancellation_sends_no_further_request():
    model = FakeStyleModel()
    outcome, sampler = sample(model, cancelled=lambda: len(model.requests) >= 2)
    assert len(model.requests) == 2 and outcome.cancelled
    assert [call.delivery for call in sampler.calls][2:] == [DeliveryState.NOT_SENT] * (len(sampler.calls) - 2)


def test_ctrl_c_propagates_after_the_request_in_flight_and_the_calls_so_far_stay_known():
    model = FakeStyleModel(interrupt_after=3)
    reviewer = LlmReviewer(model, LLM_PRODUCER)
    sampler = StyleSampler(model, reviewer, LlmSettings())
    with pytest.raises(KeyboardInterrupt):
        sampler.run(PASSAGES, "en", "pt")
    assert len(model.requests) == 4 and len(sampler.calls) == 3


def test_the_sampler_refuses_no_passage_and_a_bad_reviewer():
    model = FakeStyleModel()
    with pytest.raises(LlmCoreError, match="invalid_sample"):
        StyleSampler(model, LlmReviewer(model, LLM_PRODUCER), LlmSettings()).run((), "en", "pt")
    with pytest.raises(LlmCoreError, match="invalid_llm_settings"):
        StyleSampler(model, object(), LlmSettings())


def test_the_estimate_counts_six_translations_their_review_and_the_worst_case_redo():
    estimate = estimate_samples(LlmSettings(), PASSAGES, "en", "pt")
    assert estimate.calls == estimate.redo_calls and estimate.calls - 6 >= 1  # six translations, review batches
    assert estimate.redo_input_tokens > estimate.input_tokens > 0 and estimate.worst_output_tokens >= estimate.output_tokens
    profiled = estimate_samples(LlmSettings().with_work_profile(work_profile()), PASSAGES, "en", "pt")
    assert profiled.input_tokens > estimate.input_tokens
