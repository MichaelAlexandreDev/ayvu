"""Presentation admission and explicit overrides, without acquiring durable stores."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from ayvu.composition.builders import performance
from ayvu.interfaces.cli.automatic_performance import automatic_controls
from ayvu.interfaces.cli.translate_options import _resolve_execution_controls
from ayvu.kernel import PERFORMANCE_PROFILES, UserMode
from ayvu.preferences import AyvuConfig
from tests.support.performance_support import Clock
from tests.support.cli_translate_project_support import Session


@pytest.mark.parametrize('delay,chosen', [(1, 'standard'), (9, 'low')])
def test_explicit_controls_win_after_real_measurement(monkeypatch, delay, chosen):
    clock = Clock()
    session = Session(on_post=lambda _: clock.advance(delay))
    monkeypatch.setattr(performance, 'monotonic', clock)
    monkeypatch.setattr('ayvu.providers.libretranslate.client.requests.Session', lambda: session)
    flags = dict(workers=2, requests_per_second=1000000, retries=7, retry_backoff=2.0, retry_backoff_max=3.0,
                 chunk_limit=777)
    controls = _resolve_execution_controls(performance_profile_name='auto', mode=UserMode.DEVELOPER, **flags)
    ctx = SimpleNamespace(obj={'mode': UserMode.DEVELOPER}, params={
        **flags, 'profile_name': None, 'source': 'en', 'target': 'pt', 'epub_paths': [Path('unused.epub')],
        'network_policy': None, 'timeout': 30.0, 'dry_run': False, 'cache_only': False})
    selected = SimpleNamespace(translator='libretranslate', url='http://localhost:5000', config=AyvuConfig())
    effective = automatic_controls(ctx, selected, controls, None)
    assert effective.performance_profile_name.startswith(f'auto → {chosen}:')
    assert (effective.workers, effective.requests_per_second, effective.retries, effective.retry_backoff,
            effective.retry_backoff_max, effective.chunk_limit) == (2, 1000000, 7, 2, 3, 777)
    assert session.posts


def test_the_chosen_preset_moves_operational_controls_but_never_the_chunk_limit(monkeypatch):
    clock = Clock()
    session = Session(on_post=lambda _: clock.advance(9))
    monkeypatch.setattr(performance, 'monotonic', clock)
    monkeypatch.setattr('ayvu.providers.libretranslate.client.requests.Session', lambda: session)
    flags = dict(workers=None, requests_per_second=None, retries=None, retry_backoff=None,
                 retry_backoff_max=None, chunk_limit=None)
    controls = _resolve_execution_controls(performance_profile_name='auto', mode=UserMode.DEVELOPER, **flags)
    ctx = SimpleNamespace(obj={'mode': UserMode.DEVELOPER}, params={
        **flags, 'profile_name': None, 'source': 'en', 'target': 'pt', 'epub_paths': [Path('unused.epub')],
        'network_policy': None, 'timeout': 30.0, 'dry_run': False, 'cache_only': False})
    selected = SimpleNamespace(translator='libretranslate', url='http://localhost:5000', config=AyvuConfig())
    effective = automatic_controls(ctx, selected, controls, None)
    low, standard = PERFORMANCE_PROFILES['low'], PERFORMANCE_PROFILES['standard']
    assert effective.performance_profile_name.startswith('auto → low:')
    assert (effective.workers, effective.requests_per_second, effective.retries) == (
        low.workers, low.requests_per_second, low.retries)
    assert effective.chunk_limit == standard.chunk_limit != low.chunk_limit


def test_unreadable_metadata_keeps_the_ordinary_preflight_error_path(tmp_path, monkeypatch):
    invalid = tmp_path / 'invalid.epub'
    invalid.write_bytes(b'not an epub')
    flags = dict(workers=None, requests_per_second=None, retries=None, retry_backoff=None,
                 retry_backoff_max=None, chunk_limit=None)
    controls = _resolve_execution_controls(performance_profile_name='auto', mode=UserMode.DEVELOPER, **flags)
    ctx = SimpleNamespace(obj={'mode': UserMode.DEVELOPER}, params={
        **flags, 'profile_name': None, 'source': None, 'target': 'pt', 'epub_paths': [invalid],
        'network_policy': None, 'timeout': 30.0, 'dry_run': True, 'cache_only': False})
    selected = SimpleNamespace(translator='libretranslate', url='http://localhost:5000', config=AyvuConfig())
    def denied():
        pytest.fail('dry-run acquired a provider')
    monkeypatch.setattr('ayvu.providers.libretranslate.client.requests.Session', denied)
    effective = automatic_controls(ctx, selected, controls, None)
    assert 'seria medido ao traduzir' in effective.performance_profile_name


@pytest.mark.parametrize('loading_timeout', [False, True])
def test_ollama_plan_names_loading_with_the_real_client(monkeypatch, loading_timeout):
    import requests
    from tests.support.ollama_fakes import MODEL
    from tests.support.ollama_selection_support import OllamaTransport

    clock = Clock()

    class Transport(OllamaTransport):
        def post(self, url, **kwargs):
            if not kwargs['json']['messages']:
                self.requests.append(('POST', url, kwargs['json']))
                clock.advance(45)
                if loading_timeout:
                    raise requests.exceptions.Timeout('PRIVATE_RESPONSE')
                return self._response({'done': True})
            clock.advance(27)
            return super().post(url, **kwargs)

    transport = Transport()
    monkeypatch.setattr(performance, 'monotonic', clock)
    monkeypatch.setattr('ayvu.providers.ollama.client.requests.Session', lambda: transport)
    flags = dict(workers=None, requests_per_second=None, retries=None, retry_backoff=None,
                 retry_backoff_max=None, chunk_limit=None)
    controls = _resolve_execution_controls(performance_profile_name='auto', mode=UserMode.DEVELOPER, **flags)
    ctx = SimpleNamespace(obj={'mode': UserMode.DEVELOPER}, params={
        **flags, 'profile_name': None, 'source': 'en', 'target': 'pt', 'epub_paths': [Path('unused.epub')],
        'network_policy': None, 'timeout': 30.0, 'dry_run': False, 'cache_only': False})
    selected = SimpleNamespace(translator='ollama', url='http://localhost:11434',
                               config=AyvuConfig(translator_models={'ollama': MODEL}))
    effective = automatic_controls(ctx, selected, controls, None)
    if loading_timeout:
        assert effective.performance_profile_name == 'auto → low: o modelo demorou demais para carregar'
    else:
        assert effective.performance_profile_name.startswith('auto → standard:')
        assert 'um pedido de teste levou 27.0 s' in effective.performance_profile_name
        assert effective.performance_profile_name.endswith('; modelo carregado antes da medição')
