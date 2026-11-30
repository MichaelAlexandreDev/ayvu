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


def test_ollama_only_measures_one_worker(monkeypatch):
    from tests.support.ollama_fakes import MODEL, DIGEST_A
    import json

    clock, bodies = Clock(), []

    class Ollama(Session):
        def get(self, *args, **kwargs):
            return self._response({'models': [{'name': MODEL, 'digest': DIGEST_A}]})

        def post(self, url, *, json: dict, **kwargs):
            import json as codec
            clock.advance()
            bodies.append(json)
            units = codec.loads(json['messages'][1]['content'])
            translations = [{'id': item['id'], 'text': 'PT:' + item['text']} for item in units['segments']]
            return self._response({'done': True, 'message': {'content': codec.dumps({'translations': translations})}})

    monkeypatch.setattr('ayvu.providers.ollama.client.requests.Session', Ollama)
    result = automatic_performance(translator_name='ollama', url='http://localhost:11434', model=MODEL,
                                   language_pair=LanguagePair('en', 'pt'), clock=clock)
    assert result.choice.profile.name == 'standard'
    assert result.choice.profile.workers == 1 and len(bodies) == 3
    assert [level.workers for level in result.levels] == [1]
    assert all(SYNTHETIC_TEXT in json.loads(body['messages'][1]['content'])['segments'][0]['text'] for body in bodies)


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
