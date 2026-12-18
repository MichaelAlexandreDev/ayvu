"""The LLM core reports each result's tokens and asks the run's cost meter before every call (#380)."""
from __future__ import annotations

from http.client import RemoteDisconnected

import pytest
import requests
from urllib3.exceptions import ProtocolError

from ayvu.kernel import JobFailureFamily
from ayvu.network import resolve_network_policy
from ayvu.network.remote_http import RemoteHttpClient
from ayvu.providers import RemoteCredential
from ayvu.providers.anthropic.adapter import AnthropicAdapter
from ayvu.providers.llm import BatchPolicy, DecodingSettings, LlmSettings, LlmTranslationProvider, ModelResponse
from ayvu.providers.openai.adapter import OpenAiAdapter
from ayvu.providers.ports import DeliveryState, ProviderStatus
from ayvu.providers.prices import ModelPrice, PriceSource, ResolvedPrice
from ayvu.translation import RunMeter
from tests.support.llm_fakes import LLM_PRODUCER, FakeModel, answer, unit_request


def reported(segments, *, input_tokens=100, output_tokens=40, cached=None):
    response = answer([(item["id"], f"PT[{item['text']}]") for item in segments])
    return ModelResponse(response.finish, response.text, input_tokens, output_tokens, cached)


class Meter:
    """Records the reservations and settlements; ``room`` is how many calls fit."""

    def __init__(self, room=10**6) -> None:
        self.room, self.reserved, self.settled = room, [], []

    def reserve(self, input_tokens, max_output_tokens):
        if len(self.reserved) >= self.room:
            return None
        self.reserved.append((input_tokens, max_output_tokens))
        return len(self.reserved)

    def settle(self, reservation, spent):
        self.settled.append((reservation, spent))


def test_a_result_carries_the_tokens_the_model_reported():
    model = FakeModel(lambda segments: reported(segments, cached=5))
    result = LlmTranslationProvider(model, LLM_PRODUCER).execute(unit_request(0, "Hello reader."))
    usage = result.usage
    assert result.status is ProviderStatus.SUCCEEDED
    assert (usage.input_tokens, usage.output_tokens, usage.cached_input_tokens) == (100, 40, 5)
    assert usage.characters_submitted == len("Hello reader.")


def test_a_model_that_reports_nothing_leaves_the_tokens_unknown_not_zero():
    result = LlmTranslationProvider(FakeModel(), LLM_PRODUCER).execute(unit_request(0, "Hello reader."))
    assert (result.usage.input_tokens, result.usage.output_tokens) == (None, None)


def test_a_batch_call_is_split_over_its_units_and_the_shares_add_up():
    model = FakeModel(lambda segments: reported(segments, input_tokens=101, output_tokens=10, cached=0))
    provider = LlmTranslationProvider(model, LLM_PRODUCER, settings=LlmSettings(batch=BatchPolicy(max_units=3)))
    results = provider.execute_batch(tuple(unit_request(index, f"text {index}") for index in range(3)))
    assert len(model.requests) == 1
    assert [item.usage.input_tokens for item in results] == [34, 34, 33]
    assert sum(item.usage.output_tokens for item in results) == 10


def test_a_retried_unit_adds_its_own_call_to_its_share_of_the_failed_batch():
    broken = ModelResponse(answer([("s0", "only one")]).finish, answer([("s0", "only one")]).text, 60, 6)
    model = FakeModel(broken, lambda segments: reported(segments, input_tokens=50, output_tokens=5),
                      lambda segments: reported(segments, input_tokens=70, output_tokens=7))
    provider = LlmTranslationProvider(model, LLM_PRODUCER, settings=LlmSettings(batch=BatchPolicy(max_units=2)))
    first, second = provider.execute_batch((unit_request(0, "one"), unit_request(1, "two")))
    assert len(model.requests) == 3
    assert (first.usage.input_tokens, first.usage.output_tokens) == (30 + 50, 3 + 5)
    assert (second.usage.input_tokens, second.usage.output_tokens) == (30 + 70, 3 + 7)


def test_every_call_reserves_its_worst_case_and_is_settled_with_what_it_used():
    meter = Meter()
    model = FakeModel(lambda segments: reported(segments, input_tokens=120, output_tokens=30, cached=4))
    LlmTranslationProvider(model, LLM_PRODUCER, meter=meter).execute(unit_request(0, "Hello reader."))
    [(estimated, allowance)] = meter.reserved
    request = model.requests[0]
    assert estimated == -(-len(request.system + request.user) // 3) and allowance == request.decoding.max_output_tokens
    [(reservation, spent)] = meter.settled
    assert reservation == 1 and (spent.input_tokens, spent.output_tokens, spent.cached_input_tokens) == (120, 30, 4)


def test_a_call_that_does_not_fit_the_cap_is_never_sent():
    meter = Meter(room=0)
    model = FakeModel()
    result = LlmTranslationProvider(model, LLM_PRODUCER, meter=meter).execute(unit_request(0, "Hello reader."))
    assert model.requests == [] and meter.settled == []
    assert result.status is ProviderStatus.FAILED and result.delivery is DeliveryState.NOT_SENT
    assert (result.failure.family, result.failure.code) == (JobFailureFamily.POLICY, "cost_budget_reached")
    assert result.usage.input_tokens == 0 and result.usage.output_tokens == 0


def test_a_call_whose_outcome_is_unknown_keeps_its_whole_reservation():
    meter = Meter()
    model = FakeModel(TimeoutError("socket"))
    result = LlmTranslationProvider(model, LLM_PRODUCER, meter=meter).execute(unit_request(0, "Hello reader."))
    assert result.delivery is DeliveryState.UNKNOWN
    assert meter.settled == [(1, None)]  # nothing is known, so the reserved worst case stays counted
    assert result.usage.input_tokens is None


@pytest.mark.parametrize("adapter,model_name", [(AnthropicAdapter(), "claude-sonnet-5-5"), (OpenAiAdapter(), "gpt-6")])
def test_a_dropped_remote_post_keeps_the_full_cap_reservation_and_is_never_resent(monkeypatch, adapter, model_name):
    sent = []

    def dropped(http_adapter, request, **kwargs):
        sent.append(request.body)
        raise requests.exceptions.ConnectionError(ProtocolError("aborted", RemoteDisconnected("after body")))

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", dropped)
    client = RemoteHttpClient(resolve_network_policy("remote", adapter.BASE_URL, adapter.ALLOWED_HOSTS),
                              timeout=5, retry_delays=(0, 0), sleep=lambda _: None)
    model = adapter.model(client, RemoteCredential("sk-synthetic", adapter.CREDENTIAL_ENV), model_name)
    # This synthetic prompt fits in one input token at this deliberately coarse test estimate.
    settings = LlmSettings(batch=BatchPolicy(chars_per_token=1_000_000),
                           decoding=DecodingSettings(max_output_tokens=10, sampling=False))
    price = ResolvedPrice(ModelPrice("1", "2"), PriceSource.CONFIG, "config")
    meter = RunMeter(adapter.ADAPTER_ID, model_name, price, max_cost_micro_usd=21)
    provider = LlmTranslationProvider(model, adapter.producer(model_name), settings=settings, meter=meter)
    try:
        result = provider.execute(unit_request(0, "Synthetic text."))
        assert result.failure.code == "provider_unavailable" and result.delivery is DeliveryState.UNKNOWN
        assert len(sent) == 1
        meter.record(job_id="j", document_id="d", unit_id="u", request_id=result.request_id,
                     text="Synthetic text.", usage=result.usage, delivery=result.delivery)
        summary = meter.summary()
        assert summary.spent_micro_usd == summary.max_cost_micro_usd == 21  # 1 input + 10 * 2 output
        assert summary.run.calls == 1 and summary.run.cost_micro_usd is None
        refused = provider.execute(unit_request(1, "Synthetic text."))
        assert refused.failure.code == "cost_budget_reached" and refused.delivery is DeliveryState.NOT_SENT
        assert len(sent) == 1
    finally:
        model.close()
