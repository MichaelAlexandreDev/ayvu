"""Real synthetic runs, export privacy and write confinement of the research harness."""
from __future__ import annotations

import importlib.util
import ast
import json
import os
from pathlib import Path
import sys

import pytest

from tests.support.paths import PROJECT_ROOT


@pytest.fixture
def spike():
    spec = importlib.util.spec_from_file_location('native_hotspots_spike',
        PROJECT_ROOT / 'spikes/native-hotspots/profile.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def quick(spike, tmp_path):
    output = tmp_path / 'results.json'
    assert spike.main(['--quick', '--sandbox-ancestors', '--output', str(output)]) == 0
    return json.loads(output.read_text())


def test_quick_proves_scenarios_areas_and_worker_profiles(quick):
    for source in (PROJECT_ROOT / 'spikes/native-hotspots').glob('*.py'):
        text = source.read_text()
        tree = ast.parse(text)
        assert len(text.splitlines()) <= 400
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                assert node.end_lineno - node.lineno + 1 <= 80
            if isinstance(node, ast.Import):
                assert all(a.name.split('.')[0] in sys.stdlib_module_names | {'ayvu'} for a in node.names)
            if isinstance(node, ast.ImportFrom):
                assert node.level == 0 and node.module.split('.')[0] in sys.stdlib_module_names | {'ayvu'}
    assert len(quick['samples']) == 12
    assert len(quick['diagnostics']) == 6
    assert {(r['workers'], r['memory'], r['latency_ms'], r['cache']) for r in quick['samples']} == {
        (workers, memory, latency, cache) for workers, memory in ((1, False), (2, False), (1, True))
        for latency in (0, 1) for cache in ('cold', 'warm')}
    required = {'html', 'chunking', 'strict_result', 'cache_sqlite', 'durable_sqlite',
                'approved_memory_similarity', 'scheduling', 'epub_zip', 'sqlite_shared',
                'translator_fake', 'other'}
    for row in quick['samples']:
        assert (row['requests'] == 0) == (row['cache'] == 'warm')
        assert 0 <= row['translator_wall_seconds'] <= row['total_seconds']
        assert row['ayvu_seconds'] == pytest.approx(row['total_seconds'] - row['translator_wall_seconds'])
    for row in quick['diagnostics']:
        profile = row['profile']
        assert set(profile['areas']) == required
        assert profile['top_self'] and profile['top_cumulative']
        assert profile['worker_profiles'] == (2 if row['workers'] == 2 else 0)
        assert profile['areas']['html']['calls'] > 0
        assert profile['areas']['strict_result']['calls'] > 0
        assert profile['areas']['sqlite_shared']['self_seconds'] > 0
        assert sum(g['self_seconds'] for g in profile['areas'].values()) <= (row['workers'] + 1) * row['total_seconds']
        if row['memory'] and row['cache'] == 'cold':
            assert profile['areas']['approved_memory_similarity']['calls'] > 0


def test_json_contains_no_home_username_or_absolute_profile_path(spike, quick):
    import getpass
    home, username = str(Path.home()), getpass.getuser()
    payload = json.dumps(quick)
    assert home not in payload and username not in payload
    # Exercise export of a profile filename carrying hostile directory components.
    key = (f'/home/{username}/private-canary/dynamic.py', 1, 'generated')
    stats = type('Stats', (), {'stats': {key: (1, 1, 0.1, 0.2, {})}})()
    sanitized = json.dumps(spike.m.summarize(stats, 20))
    assert home not in sanitized and username not in sanitized
    assert 'private-canary' not in sanitized
    assert '/home/' not in sanitized


def test_all_product_writes_and_defaults_stay_in_temporary_root(spike, tmp_path, monkeypatch):
    root = tmp_path / 'isolated'
    root.mkdir()
    previous = {name: os.environ.get(name) for name in ('HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME')}
    previous_cwd = Path.cwd()
    writes, active = [], [True]

    def audit(event, args):
        if not active[0]:
            return
        targets = []
        if event == 'open' and isinstance(args[0], (str, bytes)):
            if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
                targets = [os.fsdecode(args[0])]
        elif event in ('os.mkdir', 'os.remove', 'os.rmdir', 'sqlite3.connect',
                       'os.chmod', 'os.chown', 'os.truncate', 'os.utime'):
            if isinstance(args[0], (str, bytes)):
                targets = [os.fsdecode(args[0])]
        elif event in ('os.rename', 'os.link', 'os.symlink'):
            targets = [os.fsdecode(args[0]), os.fsdecode(args[1])]
        for target in targets:
            if target == ':memory:':
                continue
            # SQLite URI uses mode=rw/ro, with no arbitrary percent-encoded names here.
            path = Path(target.removeprefix('file:').split('?', 1)[0]).resolve()
            assert path.is_relative_to(root), event
            writes.append(path)

    original = spike.w.execute

    def checked(book, latency):
        for name in previous:
            assert Path(os.environ[name]).is_relative_to(root)
        assert Path.cwd() == root
        return original(book, latency)

    monkeypatch.setattr(spike.w, 'execute', checked)
    sys.addaudithook(audit)
    try:
        spike.collect(root, quick=True, sandbox=True)
    finally:
        active[0] = False
    assert writes and any(p.suffix == '.sqlite' for p in writes)
    assert {name: os.environ.get(name) for name in previous} == previous
    assert Path.cwd() == previous_cwd


def test_overlapping_translator_intervals_use_union(spike):
    meter = spike.w.TranslatorMeter()
    for start, end in ((1, 4), (2, 3), (3, 6), (8, 9)):
        meter.record(start, end)
    assert meter.summary() == dict(requests=4, translator_wall_seconds=6,
                                  translator_service_seconds=8)


def test_sandbox_allowance_is_opt_in_and_rejects_other_unowned_parents(spike, tmp_path, monkeypatch):
    from ayvu.kernel.sqlite import MigrationError, migrations
    foreign = tmp_path / 'foreign'
    foreign.mkdir(mode=0o700)
    real_stat, original_checker = Path.stat, migrations._private_parents

    def foreign_owner(path, *args, **kwargs):
        info = real_stat(path, *args, **kwargs)
        if path == foreign:
            values = list(info)
            values[4] = 65534
            return os.stat_result(values)
        return info

    monkeypatch.setattr(Path, 'stat', foreign_owner)
    with spike.w.sandbox_ancestors(False):
        assert migrations._private_parents is original_checker
    with spike.w.sandbox_ancestors(True):
        with pytest.raises(MigrationError, match='unsafe_path'):
            migrations._private_parents(foreign / 'synthetic.sqlite')
    assert migrations._private_parents is original_checker


def test_synthetic_profiler_roots_do_not_count_as_product_time(spike):
    stats = type('Stats', (), {'stats': {
        ('profile', 0, 'profiler'): (1, 1, 100.0, 101.0, {}),
        ('profile', 0, '<function synthetic>'): (1, 1, 0.0, 1.0, {}),
        ('', 0, 'setprofile'): (1, 1, 100.0, 100.0, {}),
        ('', 0, 'execute'): (1, 1, 0.5, 0.5, {}),
    }})()
    result = spike.m.summarize(stats, 20)
    assert sum(g['self_seconds'] for g in result['areas'].values()) == 0.5
    assert len(result['top_self']) == len(result['top_cumulative']) == 1
    assert result['top_self'][0]['function'] == 'builtins:0:execute'
