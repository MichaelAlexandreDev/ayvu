"""Local-only synthetic tuning through the translation clients and provider contracts."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from time import monotonic
from uuid import uuid4

from ...content import protected_content_is_intact
from ...kernel import PERFORMANCE_PROFILES
from ...network import resolve_network_policy
from ...network.http import NetworkAuthorization
from ...providers import DiscoveryOutcome, ProviderStatus, TranslationProviderRequest, execute
from ...providers.libretranslate.adapter import LibreTranslateProvider
from ...providers.libretranslate.client import LibreTranslateTranslator, RequestRateLimiter, RoutedTranslator, TranslationRoute
from ...providers.llm import LlmSettings, LlmTranslationProvider
from ...providers.ollama.chat import OllamaChatModel
from ...providers.ollama.client import OllamaClient, OllamaError
from ...providers.ollama.discovery import find_model, ollama_producer
from ...providers.session import CliProviderSession
from ...translation import BenchmarkLevel, PROBE_TIMEOUT, SYNTHETIC_TEXT, PerformanceChoice, choose_performance, measure_performance
from .ollama import OllamaSettings, ollama_url

BENCHMARK_SECONDS = 20.0
BENCHMARK_REQUESTS = 12
MODEL_LOAD_SECONDS = 120.0
OLLAMA_PROBE_SECONDS = 180.0  # Measured on a laptop (#442): 29 s with llama3.2:3b, 133 to 139 s with qwen3:8b.


class _BudgetStop(Exception):
    pass


class _ModelLoadTimeout(Exception):
    pass


class ProbeBudget:
    """One budget for every wire call, including discovery and any core fallback.

    Each client's limiter sets its timeout immediately before HTTP, with half the
    remaining time for each of requests' connect/read phases. A rate wait that
    could consume the budget is refused before sleeping. No worker is abandoned.
    """

    def __init__(self, clock, timeout, rate):
        self.clock, self.deadline, self.timeout = clock, clock() + BENCHMARK_SECONDS, timeout
        self.rate = rate
        self.limiter = RequestRateLimiter(rate)
        self.lock = Lock()
        self.requests = 0
        self.exhausted = False

    def admit(self, client):
        with self.lock:
            remaining = self.deadline - self.clock()
            if (self.requests >= BENCHMARK_REQUESTS or remaining <= 0
                    or (self.rate is not None and 1 / self.rate >= remaining)):
                self.exhausted = True
                raise _BudgetStop()
            self.limiter.wait()
            remaining = self.deadline - self.clock()
            if remaining <= 0:
                self.exhausted = True
                raise _BudgetStop()
            client.timeout = min(self.timeout, remaining / 2)
            self.requests += 1

    def bind(self, client):
        budget = self

        class Gate:
            requests_per_second = budget.rate

            def wait(self):
                budget.admit(client)

        client.rate_limiter = Gate()
        return client


@dataclass(frozen=True)
class PerformanceTuning:
    choice: PerformanceChoice
    levels: tuple = ()
    model_loaded: bool = False


def automatic_performance(*, translator_name, url, language_pair, model=None, timeout=30.0,
                          requests_per_second=None, translation_memory=False, network_policy=None,
                          dry_run=False, cache_only=False, clock=None):
    """No book, cache, glossary or project reference can be supplied to this workflow."""
    from ...translation import PreflightError

    endpoint = ollama_url(url) if translator_name == 'ollama' else url
    decision = resolve_network_policy(network_policy, endpoint)
    if (cache_only or translator_name not in ('libretranslate', 'ollama')
            or not decision.allowed or decision.remote):
        raise PreflightError('O perfil auto exige um tradutor local e acesso HTTP loopback.',
                             'Use --performance-profile standard com provedores remotos, --network-policy none ou --cache-only.',
                             detail='automatic_tuning_incompatible')
    if dry_run:
        return PerformanceTuning(PerformanceChoice(PERFORMANCE_PROFILES['standard'], 'dry_run'))
    clock = clock or monotonic
    budget = ProbeBudget(clock, timeout, requests_per_second)
    ceiling = OllamaSettings().parallelism if translator_name == 'ollama' else PERFORMANCE_PROFILES['high'].workers
    model_loaded = False
    try:
        authorization = NetworkAuthorization(decision)
        factory = (_ollama_factory(authorization, budget, model) if translator_name == 'ollama'
                   else _libretranslate_factory(authorization, budget, language_pair))
        model_loaded = translator_name == 'ollama'

        def probe():
            provider = factory()
            try:
                request = TranslationProviderRequest(str(uuid4()), SYNTHETIC_TEXT,
                                                     language_pair.source, language_pair.target)
                result = execute(provider, request)
                if result.failure is not None and result.failure.code == 'provider_timeout':
                    return PROBE_TIMEOUT
                return (result.status is ProviderStatus.SUCCEEDED
                        and protected_content_is_intact(SYNTHETIC_TEXT, result.text))
            finally:
                provider.close()

        if translator_name == 'ollama':
            return _measure_ollama(probe, budget)

        measured = measure_performance(probe, ceiling, clock=clock, deadline=budget.deadline,
                                       translation_memory=translation_memory)
        choice = choose_performance(measured.levels, ceiling, translation_memory=translation_memory,
                                    exhausted=measured.exhausted or budget.exhausted)
        return PerformanceTuning(choice, measured.levels, model_loaded)
    except _ModelLoadTimeout:
        return PerformanceTuning(PerformanceChoice(PERFORMANCE_PROFILES['low'], 'model_load_timeout'))
    except Exception:
        choice = PerformanceChoice(PERFORMANCE_PROFILES['low'], 'budget' if budget.exhausted else 'failure')
        return PerformanceTuning(choice, model_loaded=model_loaded)


def _measure_ollama(probe, budget):
    """Check the translator once: with one worker at a time, a slow local model gains nothing from ``low`` (#442)."""
    budget.deadline = budget.clock() + 2 * OLLAMA_PROBE_SECONDS  # ``admit`` gives each wait half of what remains.
    budget.timeout = OLLAMA_PROBE_SECONDS
    started = budget.clock()
    outcome = probe()
    elapsed = max(budget.clock() - started, 0.000001)
    if elapsed >= OLLAMA_PROBE_SECONDS or outcome == PROBE_TIMEOUT:
        reason = 'timeout'
    elif budget.exhausted:
        reason = 'budget'
    elif not outcome:
        reason = 'failure'
    else:
        reason = 'ollama_measured'
    level = BenchmarkLevel(1, elapsed, elapsed, int(outcome is False),
                           1 / elapsed if outcome is True else 0, int(reason == 'timeout'))
    profile = 'standard' if reason == 'ollama_measured' else 'low'
    return PerformanceTuning(PerformanceChoice(PERFORMANCE_PROFILES[profile], reason), (level,), True)


def _libretranslate_factory(authorization, budget, pair):
    def client():
        return budget.bind(LibreTranslateTranslator(network_authorization=authorization, timeout=budget.timeout, retries=0))

    discovery = client()
    try:
        result = CliProviderSession(discovery).preflight(pair.source, pair.target)
        if result.outcome is not DiscoveryOutcome.OK:
            raise _BudgetStop()
        route = result.route
    finally:
        discovery.close()

    def factory():
        base = client()
        translator = (base if route.intermediate is None else
                      RoutedTranslator(base, TranslationRoute(route.source, route.target, route.intermediate)))
        return LibreTranslateProvider(translator, cleanup=base.close)

    return factory


def _ollama_factory(authorization, budget, model):
    def client():
        return budget.bind(OllamaClient(authorization, timeout=budget.timeout))

    discovery = client()
    try:
        installed = find_model(discovery, model)
        _load_ollama(discovery, budget, installed.name)
    finally:
        discovery.close()

    def factory():
        return LlmTranslationProvider(OllamaChatModel(client(), installed.name), ollama_producer(installed),
                                      settings=LlmSettings(rate_limit_retries=0))

    return factory


def _load_ollama(client, budget, model):
    """Load without generation; retain the wire count and restart only the measured deadline."""
    measured_timeout = budget.timeout
    budget.deadline = budget.clock() + MODEL_LOAD_SECONDS
    budget.timeout = MODEL_LOAD_SECONDS
    try:
        client.chat({'model': model, 'messages': [], 'stream': False})
    except OllamaError as error:
        if error.reason == 'timeout':
            raise _ModelLoadTimeout() from None
        raise
    finally:
        budget.timeout = measured_timeout
    if budget.clock() >= budget.deadline:
        raise _ModelLoadTimeout()
    budget.deadline = budget.clock() + BENCHMARK_SECONDS
