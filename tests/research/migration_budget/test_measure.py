"""Offline synthetic research boundaries and CLI smoke coverage for issue #265."""
from __future__ import annotations

import importlib.util
import json
import os
import pwd
import subprocess
import sys

import pytest

from ayvu.kernel.sqlite import SqliteMigrationRunner
from tests.support.paths import PROJECT_ROOT

SPIKE = PROJECT_ROOT / 'spikes' / 'migration-budget'
spec = importlib.util.spec_from_file_location('migration_budget_measure', SPIKE / 'measure.py')
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)


@pytest.fixture
def safe_environment(tmp_path, monkeypatch):
    home = tmp_path / 'isolated-private-user'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USER', 'isolated-private-user')
    monkeypatch.setenv('LOGNAME', 'isolated-private-user')
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home / 'config'))
    monkeypatch.setenv('XDG_CACHE_HOME', str(home / 'cache'))
    probe = tmp_path / 'probe'
    probe.mkdir()
    result = SqliteMigrationRunner().migrate(probe / 'probe.sqlite', probe / 'backups')
    if result.error == 'unsafe_path':
        pytest.skip('sandbox ancestor ownership is refused by the real migration runner')
    assert result.ok
    return home


def snapshot(root, excluding=None):
    return {str(path.relative_to(root)): path.read_bytes() if path.is_file() else None
            for path in root.rglob('*') if excluding is None or not path.is_relative_to(excluding)}


def test_generator_stays_inside_its_owned_temporary_directory(tmp_path, safe_environment):
    before = snapshot(tmp_path)
    home_before = snapshot(safe_environment)
    with measure.synthetic.workspace(tmp_path) as work:
        for kind, size, version in (('project', 2, 7), ('project', 2, 6),
                                    ('memory', 3, 3), ('memory', 3, 2)):
            database, _ = work.fixture(kind, size, version)
            assert database.is_relative_to(work.root)
            assert database.stat().st_size > 0
        assert snapshot(tmp_path, excluding=work.root) == before
        assert snapshot(safe_environment) == home_before
    assert snapshot(tmp_path) == before


def test_json_contains_neither_home_nor_username(tmp_path, safe_environment):
    output = tmp_path / 'output'
    assert measure.main(['--quick', '--temp-parent', str(tmp_path), '--output-dir', str(output),
                         '--label', f'{safe_environment}/isolated-private-user']) == 0
    encoded = (output / 'measurement.json').read_text()
    assert str(safe_environment) not in encoded
    assert 'isolated-private-user' not in encoded
    assert pwd.getpwuid(os.getuid()).pw_name not in encoded
    assert '[redacted]' in encoded
    assert json.loads(encoded)['machine']['filesystem'] != 'unknown'


def test_quick_cli_covers_scenarios_steps_and_verified_backups(tmp_path, safe_environment):
    output = tmp_path / 'output'
    completed = subprocess.run([sys.executable, str(SPIKE / 'measure.py'), '--quick',
        '--temp-parent', str(tmp_path), '--output-dir', str(output)], cwd=tmp_path,
        capture_output=True, text=True, timeout=60, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    assert completed.returncode == 0, completed.stderr
    report = json.loads((output / 'measurement.json').read_text())
    expected_steps = {'lock', 'connect', 'integrity', 'backup_copy', 'backup_verify',
                      'apply', 'fsync_file', 'fsync_directory', 'other'}
    expected = {(kind, size, scenario) for kind, sizes in (('project', [0, 2]), ('memory', [0, 3]))
                for size in sizes for scenario in ('unchanged', 'upgraded')}
    expected |= {(kind, 0, 'created') for kind in ('project', 'memory')}
    assert {(row['database'], row['size'], row['scenario']) for row in report['results']} == expected
    for row in report['results']:
        assert set(row['steps']) == expected_steps
        assert row['worst_seconds'] >= row['median_seconds'] > 0
        sample = row['samples'][0]
        assert sample['status'] == row['scenario']
        assert set(sample['steps_seconds']) == expected_steps
        assert abs(sum(sample['steps_seconds'].values()) - sample['total_seconds']) < 0.001
        for step in ('lock', 'connect'):
            assert sample['step_calls'][step] > 0
        if row['scenario'] == 'upgraded':
            assert sample['backup_verified']
            for step in ('backup_copy', 'backup_verify', 'apply', 'fsync_file', 'fsync_directory'):
                assert sample['step_calls'][step] > 0
        elif row['scenario'] == 'unchanged':
            assert sample['step_calls']['integrity'] == 0
            assert not sample['backup_verified']
            assert sample['step_calls']['backup_copy'] == 0
            assert sample['step_calls']['apply'] == 0
    opening = report['project_open']
    assert opening['status'] == 'measured'
    assert opening['first_open_calls'] == opening['reopen_calls'] == 3


def test_fixture_cache_is_filled_once_and_reused_without_rebuilding(tmp_path, safe_environment, monkeypatch):
    cache = tmp_path / 'fixtures'
    assert measure.main(['--quick', '--temp-parent', str(tmp_path), '--fixtures-only',
                         '--fixture-cache', str(cache)]) == 0
    stored = sorted(path.name for path in cache.iterdir())
    assert stored == sorted(f'{kind}-{size}-v{version}.{suffix}'
                            for kind, sizes, versions in (('project', (0, 2), (6, 7)), ('memory', (0, 3), (2, 3)))
                            for size in sizes for version in versions for suffix in ('sqlite', 'json'))
    assert sorted(path.name for path in tmp_path.iterdir()) == ['fixtures', 'isolated-private-user', 'probe']

    def refuse(*_):
        raise AssertionError('fixture rebuilt')
    monkeypatch.setattr(measure.synthetic.Workspace, 'build', refuse)
    with measure.synthetic.workspace(tmp_path, cache) as work:
        database, population = work.fixture('memory', 3, 3)
    assert database == cache / 'memory-3-v3.sqlite'
    assert population == {'approved_entries': 3, 'provenance': 6}


def test_cold_cache_evicts_each_copy_before_it_is_measured(tmp_path, safe_environment, monkeypatch):
    evicted = []
    real = os.posix_fadvise
    def spy(descriptor, offset, length, advice):
        evicted.append((os.readlink(f'/proc/self/fd/{descriptor}'), advice))
        return real(descriptor, offset, length, advice)
    monkeypatch.setattr(measure.os, 'posix_fadvise', spy)
    with measure.synthetic.workspace(tmp_path) as work:
        row = measure.measure_case(work, 'project', 2, 'unchanged', 2, cold=True)
        warm = measure.measure_case(work, 'project', 2, 'unchanged', 1)
    assert [sample['status'] for sample in row['samples'] + warm['samples']] == ['unchanged'] * 3
    assert len(evicted) == 2
    assert all(path.endswith('measured.sqlite') and advice == os.POSIX_FADV_DONTNEED for path, advice in evicted)
