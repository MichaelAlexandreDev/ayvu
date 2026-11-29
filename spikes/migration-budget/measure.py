#!/usr/bin/env python3
"""Measure synthetic SQLite migrations without touching user projects or defaults."""
from __future__ import annotations

import argparse
from collections import Counter
import getpass
import importlib.util
import json
import os
from pathlib import Path
import platform
import pwd
import shutil
import statistics
import sys
from unittest.mock import patch

# Allow the documented plain-python invocation without installing the project.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))


def load_helper(name):
    spec = importlib.util.spec_from_file_location('migration_budget_' + name,
                                                Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


synthetic = load_helper('synthetic')
timing = load_helper('timing')


def machine(root):
    cpu = platform.machine()
    try:
        lines = Path('/proc/cpuinfo').read_text().splitlines()
        cpu = next(line.split(':', 1)[1].strip() for line in lines if line.startswith('model name'))
    except (OSError, StopIteration):
        pass
    filesystem = 'unknown'
    longest = -1
    try:
        for line in Path('/proc/mounts').read_text().splitlines():
            fields = line.split()
            mount = Path(fields[1].replace('\\040', ' ').replace('\\011', '\t').replace('\\134', '\\'))
            if root.is_relative_to(mount) and len(str(mount)) > longest:
                filesystem, longest = fields[2], len(str(mount))
    except OSError:
        pass
    device = root.stat().st_dev
    return {'cpu': cpu, 'logical_cores': os.cpu_count(), 'architecture': platform.machine(),
            'kernel': platform.release(), 'system': platform.system(), 'filesystem': filesystem,
            'filesystem_device': {'major': os.major(device), 'minor': os.minor(device)},
            'python': platform.python_version()}


def redact(value):
    """Scrub even caller labels and unusual CPU/kernel strings; never serialize paths."""
    private = {str(Path.home()), os.environ.get('HOME'), os.environ.get('USER'),
               os.environ.get('LOGNAME'), getpass.getuser(), pwd.getpwuid(os.getuid()).pw_name}
    private.discard(None)
    private.discard('')
    def clean(item):
        if isinstance(item, str):
            for token in sorted(private, key=len, reverse=True):
                item = item.replace(token, '[redacted]')
            return item
        if isinstance(item, dict):
            return {key: clean(part) for key, part in item.items()}
        if isinstance(item, (list, tuple)):
            return [clean(part) for part in item]
        return item
    return clean(value)


def summarize(samples):
    totals = [sample['total_seconds'] for sample in samples]
    steps = {step: {'median_seconds': statistics.median(sample['steps_seconds'][step] for sample in samples),
                    'worst_seconds': max(sample['steps_seconds'][step] for sample in samples)}
             for step in timing.STEPS}
    return {'median_seconds': statistics.median(totals), 'worst_seconds': max(totals),
            'steps': steps, 'dominant_step': max(steps, key=lambda step: steps[step]['median_seconds']),
            'status_counts': dict(Counter(sample['status'] for sample in samples)), 'samples': samples}


def evict(database):
    """Drop the copy's clean pages, so the measured open reads the disk (no root needed)."""
    descriptor = os.open(database, os.O_RDONLY)
    try:
        os.fsync(descriptor)
        os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_DONTNEED)
    finally:
        os.close(descriptor)


def measure_case(work, kind, size, scenario, repetitions, cold=False):
    registry = synthetic.REGISTRIES[kind]
    previous = len(registry) - 1
    source, population = None, {}
    if scenario != 'created':
        version = previous if scenario == 'upgraded' else len(registry)
        try:
            source, population = work.fixture(kind, size, version)
        except RuntimeError as error:
            return {'database': kind, 'size': size, 'scenario': scenario,
                    'setup_error': str(error), 'samples': []}
    samples = []
    for _ in range(repetitions):
        directory = work.directory()
        database = directory / 'measured.sqlite'
        if source is not None:
            shutil.copyfile(source, database)
            if cold:
                evict(database)
        before_bytes = database.stat().st_size if database.exists() else 0
        runner = synthetic.SqliteMigrationRunner(registry)
        sample = timing.Timing().measure(runner, database, directory / 'backups')
        sample['database_bytes_before'] = before_bytes
        sample['database_bytes_after'] = database.stat().st_size if database.exists() else 0
        samples.append(sample)
    return {'database': kind, 'size': size, 'scenario': scenario, 'population': population,
            'target_version': len(registry), **summarize(samples)}


def count_project_open(work):
    """Construct only the storage composition, with a runtime that refuses execution."""
    try:
        from ayvu.composition.builders.translate_project import open_translate_project
        from ayvu.projects.store import ProjectJsonRepository, build_project_request
    except ImportError:
        return {'status': 'unavailable', 'reason': 'composition_dependencies_unavailable'}
    directory = work.directory()
    source = directory / 'synthetic-source.bin'
    source.write_bytes(b'Synthetic source, not a book.')
    processing = directory / 'workspace'
    project = ProjectJsonRepository(processing).create(build_project_request(source, source='en', target='pt-br'))
    original = synthetic.SqliteMigrationRunner.migrate
    calls = []
    def counted(runner, *args, **kwargs):
        result = original(runner, *args, **kwargs)
        calls.append(result)
        return result
    class OfflineRuntime:
        def execute(self, *args, **kwargs):
            raise AssertionError('runtime_must_not_execute')
    with patch.object(synthetic.SqliteMigrationRunner, 'migrate', counted):
        for _ in range(2):
            start = len(calls)
            open_translate_project(processing, project.project_id, source, directory / 'output.bin',
                                   overwrite=False, runtime=OfflineRuntime())
            if any(not result.ok for result in calls[start:]):
                raise RuntimeError('composition_open_failed')
    return {'status': 'measured', 'first_open_calls': start, 'reopen_calls': len(calls) - start,
            'statuses': [result.status for result in calls],
            'scope': 'open_translate_project storage construction; no preflight, remote consent, usage or optional memory'}


def prepare_fixtures(options):
    """Fill the fixture cache only, so throttled runs do not spend hours generating history."""
    with synthetic.workspace(options.temp_parent, options.fixture_cache) as work:
        for kind, sizes in (('project', options.project_sizes), ('memory', options.memory_sizes)):
            registry = synthetic.REGISTRIES[kind]
            for size in sizes:
                for version in (len(registry) - 1, len(registry)):
                    work.fixture(kind, size, version)


def collect(options):
    with synthetic.workspace(options.temp_parent, options.fixture_cache) as work:
        results = []
        for kind, sizes in (('project', options.project_sizes), ('memory', options.memory_sizes)):
            # Creation always starts empty; populated fixtures apply to reopen/upgrade only.
            results.append(measure_case(work, kind, 0, 'created', options.repetitions))
            for size in sizes:
                for scenario in ('unchanged', 'upgraded'):
                    results.append(measure_case(work, kind, size, scenario, options.repetitions,
                                                options.cold_cache))
        report = {'schema_version': 1, 'machine': machine(work.root),
                  'settings': {'label': options.label, 'repetitions': options.repetitions,
                               'project_sizes': options.project_sizes, 'memory_sizes': options.memory_sizes,
                               'read_bps': options.read_bps, 'write_bps': options.write_bps,
                               'read_iops': options.read_iops, 'write_iops': options.write_iops, 'cpus': options.cpus,
                               'budget_seconds': 5.0, 'busy_timeout_seconds': 0.5,
                               'page_cache': ('cold: each copy is evicted before its open' if options.cold_cache
                                              else 'warm: fixtures and copies stay in the page cache')},
                  'results': results}
        try:
            report['project_open'] = count_project_open(work)
        except (RuntimeError, ValueError):
            report['project_open'] = {'status': 'unavailable', 'reason': 'storage_open_failed'}
    return redact(report)


def positive(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('must be positive')
    return number


def sizes(value):
    try:
        numbers = sorted({int(part) for part in value.split(',')} | {0})
        if numbers[0] < 0:
            raise ValueError
        return numbers
    except ValueError:
        raise argparse.ArgumentTypeError('expected comma-separated nonnegative sizes') from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--label', default='native')
    parser.add_argument('--repetitions', type=positive, default=5)
    parser.add_argument('--project-sizes', type=sizes, default=sizes('100,500,2000'))
    parser.add_argument('--memory-sizes', type=sizes, default=sizes('1000,10000'))
    parser.add_argument('--temp-parent', type=Path)
    parser.add_argument('--read-bps', type=positive)
    parser.add_argument('--write-bps', type=positive)
    parser.add_argument('--read-iops', type=positive)
    parser.add_argument('--write-iops', type=positive)
    parser.add_argument('--cpus', type=float)
    parser.add_argument('--fixture-cache', type=Path, help='reuse or keep generated fixtures here')
    parser.add_argument('--fixtures-only', action='store_true', help='fill --fixture-cache and stop')
    parser.add_argument('--cold-cache', action='store_true', help='evict each copy before its open')
    parser.add_argument('--quick', action='store_true')
    options = parser.parse_args(argv)
    if options.quick:
        options.project_sizes, options.memory_sizes = [0, 2], [0, 3]
        options.repetitions = 1
    if options.fixtures_only:
        if options.fixture_cache is None:
            parser.error('--fixtures-only needs --fixture-cache')
        prepare_fixtures(options)
        return 0
    if options.output_dir is None:
        parser.error('--output-dir is required')
    report = collect(options)
    options.output_dir.mkdir(parents=True, exist_ok=True)
    output = options.output_dir / 'measurement.json'
    output.write_text(json.dumps(report, indent=2, ensure_ascii=True) + '\n', encoding='utf-8')
    failed = any(result.get('setup_error') or any(sample['status'] == 'failed'
                 for sample in result['samples']) for result in report['results'])
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
