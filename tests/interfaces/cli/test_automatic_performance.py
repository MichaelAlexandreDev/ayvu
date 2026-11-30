"""Opt-in tuning through the real CLI/runtime and an in-process loopback transport."""
import sqlite3

import pytest

from ayvu.composition.builders import performance
from ayvu.composition.builders.translate_project import v2_cache_path
from ayvu.translation import SYNTHETIC_TEXT
from tests.support.cli_rich_runtime_support import config, invoke, isolate, text  # noqa: F401
from tests.support.cli_translate_project_support import Session, _book, _jobs

from tests.support.performance_support import Clock


@pytest.fixture
def measured(tmp_path, monkeypatch):
    config(tmp_path)
    clock = Clock()
    monkeypatch.setattr(performance, 'monotonic', clock)
    session = Session(on_post=lambda _: clock.advance())
    return _book(tmp_path / 'book.epub'), session, clock


def test_auto_measures_only_synthetic_text_then_translates(tmp_path, monkeypatch, measured):
    source, session, _ = measured
    result, _ = invoke(tmp_path, monkeypatch, source, '--performance-profile', 'auto', session=session)
    assert result.exit_code == 0, (text(result), result.exception)
    assert 'auto → standard' in text(result) and 'sem falhas' in text(result)
    assert session.posts[:5] == [SYNTHETIC_TEXT] * 5
    assert SYNTHETIC_TEXT not in session.posts[5:]
    assert 'Hello reader.' in session.posts[5:]
    assert (tmp_path / 'out.epub').exists()
    assert len(_jobs(tmp_path)) == 1


def test_auto_overrides_win_over_low_preset(tmp_path, monkeypatch, measured):
    source, session, clock = measured
    session.on_post = lambda _: clock.advance(9)
    result, _ = invoke(tmp_path, monkeypatch, source, '--performance-profile', 'auto', '--workers', '2',
                       '--requests-per-second', '1000000', '--chunk-limit', '777', '--retries', '0',
                       '--retry-backoff', '0', '--retry-backoff-max', '0', session=session)
    assert result.exit_code == 0, (text(result), result.exception)
    assert 'auto → low' in text(result)
    assert '2 (parallel' in text(result) and '1e+06' in text(result) and 'disabled' in text(result)
    import json
    checkpoints = [json.loads(path.read_text()) for path in (tmp_path / 'processing').rglob('*.json')]
    controls = [value for value in checkpoints if value.get('chunk_limit') == 777]
    assert controls
    assert any(value['workers'] == 2 and value['retry_backoff'] == 0 and value['retry_backoff_max'] == 0
               for value in controls)


def test_dry_run_sends_nothing_and_explains_deferred_tuning(tmp_path, monkeypatch, measured):
    source, session, _ = measured
    session.get = lambda *a, **k: pytest.fail('dry-run cannot discover a provider')
    result, _ = invoke(tmp_path, monkeypatch, source, '--performance-profile', 'auto', '--dry-run', session=session)
    assert result.exit_code == 0, (text(result), result.exception)
    assert session.posts == []
    assert 'seria medido ao traduzir' in text(result)


@pytest.mark.parametrize('arguments', [('--network-policy', 'none'), ('--cache-only',),
                                      ('--translator', 'anthropic', '--model', 'claude-test'),
                                      ('--url', 'http://example.com')])
def test_incompatible_auto_is_refused_without_requests(tmp_path, monkeypatch, measured, arguments):
    source, session, _ = measured
    session.get = lambda *a, **k: pytest.fail('no discovery allowed')
    result, _ = invoke(tmp_path, monkeypatch, source, '--performance-profile', 'auto', *arguments, session=session)
    assert result.exit_code == 1, (text(result), result.exception)
    assert 'O perfil auto exige um tradutor local' in text(result)
    assert session.posts == []
    assert _jobs(tmp_path) == []


def test_auto_standard_reuses_standard_cache_without_storing_probes(tmp_path, monkeypatch, measured):
    source, session, _ = measured
    result, _ = invoke(tmp_path, monkeypatch, source, '--performance-profile', 'standard', session=session)
    assert result.exit_code == 0, text(result)
    with sqlite3.connect(v2_cache_path(tmp_path / 'cache.sqlite')) as database:
        before = database.execute('SELECT count(*) FROM cache_entries_v2').fetchone()[0]
    session.posts.clear()
    result, _ = invoke(tmp_path, monkeypatch, source, '--performance-profile', 'auto', '--overwrite', session=session)
    assert result.exit_code == 0, (text(result), result.exception)
    assert 'auto → standard' in text(result)
    assert session.posts == [SYNTHETIC_TEXT] * 5
    with sqlite3.connect(v2_cache_path(tmp_path / 'cache.sqlite')) as database:
        assert database.execute('SELECT count(*) FROM cache_entries_v2').fetchone()[0] == before


def test_translation_memory_only_measures_sequential_requests(tmp_path, monkeypatch, measured):
    source, session, _ = measured
    result, _ = invoke(tmp_path, monkeypatch, source, '--performance-profile', 'auto', '--translation-memory', session=session)
    assert result.exit_code == 0, (text(result), result.exception)
    assert session.posts[:3] == [SYNTHETIC_TEXT] * 3
    assert session.posts.count(SYNTHETIC_TEXT) == 3
    assert '1 (sequential)' in text(result)
