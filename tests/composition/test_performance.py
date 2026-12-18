"""Synthetic tuning uses existing clients, strict results and a shared wire budget."""
from types import SimpleNamespace

import pytest
import requests

from ayvu.composition.builders.performance import ProbeBudget, automatic_performance
from ayvu.kernel import LanguagePair
from ayvu.translation import SYNTHETIC_TEXT, measure_performance
from tests.support.performance_support import Clock
from tests.support.cli_translate_project_support import Session


def tuned(monkeypatch, *, failure=None, delay=1, **kwargs):
    clock = Clock()
    session = Session(on_post=lambda _: clock.advance(delay() if callable(delay) else delay))
    if failure is not None:
        original = session.post

        def post(*args, **values):
            response = original(*args, **values)
            if failure == 'timeout':
                raise requests.exceptions.Timeout('PRIVATE_RESPONSE')
            if failure == 'invalid':
                return session._response({'translatedText': 'Dropped all placeholders'})
            return session._response({'error': 'PRIVATE_RESPONSE'}, failure)

        session.post = post
    monkeypatch.setattr('ayvu.providers.libretranslate.client.requests.Session', lambda: session)
    result = automatic_performance(translator_name='libretranslate', url='http://localhost:5000',
                                   language_pair=LanguagePair('en', 'pt'), clock=clock, **kwargs)
    return result, session


def test_measured_stats_and_strict_synthetic_requests(monkeypatch):
    result, session = tuned(monkeypatch)
    assert result.choice.profile.name == 'standard'
    assert [(s.workers, s.median_seconds, s.maximum_seconds, s.failures, s.requests_per_second)
            for s in result.levels] == [(1, 1, 1, 0, 1), (2, 1, 1, 0, 1)]
    assert session.posts == [SYNTHETIC_TEXT] * 5


@pytest.mark.parametrize('failure', [429, 500, 'invalid'])
def test_first_failure_selects_low_without_retry_or_leaking_response(monkeypatch, failure):
    result, session = tuned(monkeypatch, failure=failure)
    assert (result.choice.profile.name, result.choice.reason) == ('low', 'failure')
    assert len(session.posts) == 1
    assert (result.levels[0].failures, result.levels[0].timeouts) == (1, 0)
    assert 'PRIVATE_RESPONSE' not in repr(result)


def test_a_probe_that_runs_out_of_time_is_slow_not_broken(monkeypatch):
    # A local model that is still loading answers after the benchmark's per-call timeout.
    result, session = tuned(monkeypatch, failure='timeout')
    assert (result.choice.profile.name, result.choice.reason) == ('low', 'timeout')
    assert len(session.posts) == 1
    assert (result.levels[0].failures, result.levels[0].timeouts) == (0, 1)
    assert 'PRIVATE_RESPONSE' not in repr(result)


def test_deadline_exhaustion_stops_and_selects_low(monkeypatch):
    result, session = tuned(monkeypatch, delay=21)
    assert (result.choice.profile.name, result.choice.reason) == ('low', 'budget')
    assert len(session.posts) == 1


def test_wire_budget_includes_discovery_and_never_sends_thirteenth_request():
    clock = Clock()
    budget = ProbeBudget(clock, 30, None)
    client = budget.bind(SimpleNamespace(timeout=30))
    for _ in range(12):
        client.rate_limiter.wait()
        assert client.timeout == 10
    with pytest.raises(Exception):
        client.rate_limiter.wait()
    assert budget.requests == 12 and budget.exhausted


def test_rate_wait_cannot_spend_whole_time_budget():
    budget = ProbeBudget(Clock(), 30, 0.01)
    client = budget.bind(SimpleNamespace(timeout=30))
    with pytest.raises(Exception):
        client.rate_limiter.wait()
    assert budget.requests == 0 and budget.exhausted


@pytest.mark.parametrize('ceiling,memory,expected', [(1, False, [1]), (2, False, [1, 2]), (4, True, [1])])
def test_sampler_never_exceeds_provider_or_memory_ceiling(ceiling, memory, expected):
    clock = Clock()

    def probe():
        clock.advance()
        return True

    measured = measure_performance(probe, ceiling, clock=clock, deadline=20, translation_memory=memory)
    assert [level.workers for level in measured.levels] == expected


def ollama_tuned(monkeypatch, *, load_delay=45, load_failure=None, probe_delay=1, probe_failure=None, **kwargs):
    import json as codec
    from tests.support.ollama_fakes import MODEL, DIGEST_A

    clock, calls = Clock(), []

    class Ollama(Session):
        def get(self, url, **kwargs):
            calls.append(('GET', url, None, kwargs['timeout']))
            return self._response({'models': [{'name': MODEL, 'digest': DIGEST_A}]})

        def post(self, url, *, json, **kwargs):
            calls.append(('POST', url, json, kwargs['timeout']))
            if not json['messages']:
                clock.advance(load_delay)
                if load_failure == 'timeout':
                    raise requests.exceptions.Timeout('PRIVATE_RESPONSE')
                if load_failure:
                    return self._response({'error': 'PRIVATE_RESPONSE'}, load_failure)
                return self._response({'done': True})
            clock.advance(probe_delay)
            if probe_failure == 'timeout':
                raise requests.exceptions.Timeout('PRIVATE_RESPONSE')
            if probe_failure == 500:
                return self._response({'error': 'PRIVATE_RESPONSE'}, 500)
            units = codec.loads(json['messages'][1]['content'])
            translations = [{'id': item['id'], 'text': ('broken' if probe_failure == 'invalid' else 'PT:' + item['text'])} for item in units['segments']]
            return self._response({'done': True, 'message': {'content': codec.dumps({'translations': translations})}})

    monkeypatch.setattr('ayvu.providers.ollama.client.requests.Session', Ollama)
    result = automatic_performance(translator_name='ollama', url='http://localhost:11434', model=MODEL,
                                   language_pair=LanguagePair('en', 'pt'), clock=clock, **kwargs)
    return result, calls


def test_ollama_loads_before_measuring_one_worker(monkeypatch):
    import json
    from tests.support.ollama_fakes import MODEL

    result, calls = ollama_tuned(monkeypatch)
    assert result.choice.profile.name == 'standard'
    assert result.model_loaded is True
    assert result.choice.profile.workers == 1
    assert [(s.workers, s.median_seconds, s.maximum_seconds, s.requests_per_second)
            for s in result.levels] == [(1, 1, 1, 1)]
    assert [(method, url.rsplit('/', 1)[1]) for method, url, _, _ in calls] == [
        ('GET', 'tags'), *[('POST', 'chat')] * 2]
    assert calls[1][2] == {'model': MODEL, 'messages': [], 'stream': False}
    assert calls[1][3] == 60  # Half of the separate 120-second connect/read budget.
    assert [call[3] for call in calls[2:]] == [180]
    for _, _, body, _ in calls[2:]:
        segments = json.loads(body['messages'][1]['content'])['segments']
        assert [item['text'] for item in segments] == [SYNTHETIC_TEXT]
    assert 'Hello reader.' not in repr(calls)


@pytest.mark.parametrize('failure,delay,reason', [('timeout', 60, 'model_load_timeout'),
                                                (None, 121, 'model_load_timeout'),
                                                (500, 1, 'failure')])
def test_ollama_load_failure_stops_before_probes(monkeypatch, failure, delay, reason):
    result, calls = ollama_tuned(monkeypatch, load_delay=delay, load_failure=failure)
    assert (result.choice.profile.name, result.choice.reason) == ('low', reason)
    assert result.levels == () and not result.model_loaded
    assert len(calls) == 2
    assert 'PRIVATE_RESPONSE' not in repr(result)


def test_ollama_load_counts_toward_wire_budget(monkeypatch):
    monkeypatch.setattr('ayvu.composition.builders.performance.BENCHMARK_REQUESTS', 2)
    result, calls = ollama_tuned(monkeypatch)
    assert (result.choice.profile.name, result.choice.reason) == ('low', 'budget')
    assert len(calls) == 2  # Discovery and load exhaust the request count.
    assert calls[1][2]['messages'] == []


@pytest.mark.parametrize('delay,failure,profile,reason', [
    (27, None, 'standard', 'ollama_measured'),
    (139, None, 'standard', 'ollama_measured'),
    (180, None, 'low', 'timeout'),
    (1, 'timeout', 'low', 'timeout'),
    (1, 'invalid', 'low', 'failure'),
    (1, 500, 'low', 'failure'),
])
def test_ollama_single_probe_outcomes(monkeypatch, delay, failure, profile, reason):
    result, calls = ollama_tuned(monkeypatch, probe_delay=delay, probe_failure=failure)
    assert (result.choice.profile.name, result.choice.reason) == (profile, reason)
    assert result.levels[0].median_seconds == delay
    assert len(calls) == 3
    assert calls[-1][3] == 180


def test_ollama_probe_propagates_cancellation(monkeypatch):
    def interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr('ayvu.composition.builders.performance._ollama_factory',
                        lambda *args: lambda: interrupted())
    with pytest.raises(KeyboardInterrupt):
        automatic_performance(translator_name='ollama', url='http://localhost:11434', model='test',
                              language_pair=LanguagePair('en', 'pt'), clock=Clock())


def test_ollama_dry_run_never_acquires_transport(monkeypatch):
    result, calls = ollama_tuned(monkeypatch, dry_run=True)
    assert result.choice.reason == 'dry_run'
    assert calls == []
    assert not result.model_loaded


def test_throughput_gains_select_four_workers(monkeypatch):
    calls = iter([1, 1, 1, 0.5, 0.5, 0.25, 0.25, 0.25, 0.25])
    result, session = tuned(monkeypatch, delay=lambda: next(calls))
    assert result.choice.profile.name == 'high' and result.choice.profile.workers == 4
    assert result.choice.throughput_ratio == 4
    assert [level.workers for level in result.levels] == [1, 2, 4]
    assert len(session.posts) == 9


def test_effective_auto_standard_has_the_same_cache_fingerprint(monkeypatch):
    from datetime import UTC, datetime
    from ayvu.composition.builders.rich_provider import LibreTranslateBinding
    from ayvu.kernel import PERFORMANCE_PROFILES, TranslationOptions
    from ayvu.knowledge.glossary import Glossary
    from ayvu.providers.libretranslate.client import LibreTranslateTranslator

    tuned_result, _ = tuned(monkeypatch)
    binding = LibreTranslateBinding('test-model', lambda: datetime(2026, 1, 1, tzinfo=UTC))
    prepared = SimpleNamespace(translator=LibreTranslateTranslator(), glossary=Glossary())
    def plan(profile):
        return binding.plan(prepared, TranslationOptions(LanguagePair('en', 'pt'), chunk_limit=profile.chunk_limit,
                                                         workers=profile.workers))
    automatic, standard, low = (plan(profile) for profile in
                                (tuned_result.choice.profile, PERFORMANCE_PROFILES['standard'], PERFORMANCE_PROFILES['low']))
    assert automatic.semantic_fingerprint == standard.semantic_fingerprint
    assert automatic.raw_fingerprint == standard.raw_fingerprint
    assert low.semantic_fingerprint != standard.semantic_fingerprint


@pytest.mark.parametrize('settings', [dict(cache_only=True), dict(network_policy='none'),
                                     dict(translator_name='anthropic'), dict(url='http://example.com')])
def test_incompatible_modes_refuse_before_acquiring_transport(monkeypatch, settings):
    from ayvu.translation import PreflightError

    def denied():
        pytest.fail('incompatible auto acquired a session')

    monkeypatch.setattr('ayvu.providers.libretranslate.client.requests.Session', denied)
    arguments = dict(translator_name='libretranslate', url='http://localhost:5000', language_pair=LanguagePair('en', 'pt'))
    with pytest.raises(PreflightError, match='O perfil auto exige'):
        automatic_performance(**{**arguments, **settings})
