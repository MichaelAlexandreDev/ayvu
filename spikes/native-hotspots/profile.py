"""Measure synthetic translation through the real CLI composition, without network."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import tempfile
import time

# cProfile imports the stdlib module named profile. Do not shadow it with this CLI.
_DIRECTORY = Path(__file__).resolve().parent
sys.path[:] = [p for p in sys.path if Path(p or '.').resolve() != _DIRECTORY]
sys.dont_write_bytecode = True


def sibling(name):
    spec = importlib.util.spec_from_file_location(f'native_hotspots_{name}', _DIRECTORY / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


w = sibling('workload')
m = sibling('measurements')


def load():
    path = Path('/proc/loadavg')
    return [float(value) for value in path.read_text().split()[:3]] if path.exists() else None


def sample(book, latency, diagnostic=False):
    before = load()
    start = time.perf_counter()
    if diagnostic:
        result, profile = m.profiled(lambda: w.execute(book, latency))
    else:
        result, profile = w.execute(book, latency), None
    elapsed = time.perf_counter() - start
    return dict(total_seconds=elapsed, ayvu_seconds=elapsed - result['translator_wall_seconds'],
                **result, load_before=before, load_after=load(), profile=profile)


def cases(sizes, latencies, repetitions):
    for chapters in sizes:
        for workers, memory in ((1, False), (2, False), (1, True)):
            for latency in latencies:
                for repeat in range(repetitions):
                    yield chapters, workers, memory, latency, repeat


def summarize(rows):
    keys = ('chapters', 'workers', 'memory', 'latency_ms', 'cache')
    groups = {}
    for row in rows:
        groups.setdefault(tuple(row[key] for key in keys), []).append(row)
    fields = ('total_seconds', 'translator_wall_seconds', 'translator_service_seconds', 'ayvu_seconds')
    return [dict(zip(keys, key), repetitions=len(group),
                 **{field: statistics.median(row[field] for row in group) for field in fields},
                 total_min_seconds=min(row['total_seconds'] for row in group),
                 total_max_seconds=max(row['total_seconds'] for row in group))
            for key, group in groups.items()]


def collect(root, *, quick=False, repetitions=3, sizes=None, latencies=None, sandbox=False):
    sizes = sizes or ([2] if quick else [10, 100, 500])
    latencies = latencies if latencies is not None else ([0, 1] if quick else [0, 50])
    repetitions = 1 if quick else repetitions
    rows, diagnostics = [], []
    with w.isolated(root), w.sandbox_ancestors(sandbox):
        # Warm imports outside measured calls, still inside the isolated environment.
        import ayvu.composition.cli  # noqa: F401
        for index, (chapters, workers, memory, latency, repeat) in enumerate(cases(sizes, latencies, repetitions)):
            book, _ = w.request(root / f'timing-{index}', chapters, workers, memory)
            for cache in ('cold', 'warm'):
                result = sample(book, latency / 1000)
                if (cache == 'cold' and not result['requests']) or (cache == 'warm' and result['requests']):
                    raise RuntimeError('cache_scenario_not_proven')
                rows.append(dict(chapters=chapters, workers=workers, memory=memory, latency_ms=latency,
                                 repetition=repeat, cache=cache, **result))
        # Separate zero-latency diagnostics: profiling overhead never enters timing medians.
        for index, (chapters, workers, memory, _, _) in enumerate(cases(sizes, [0], 1)):
            book, _ = w.request(root / f'diagnostic-{index}', chapters, workers, memory)
            for cache in ('cold', 'warm'):
                diagnostics.append(dict(chapters=chapters, workers=workers, memory=memory, cache=cache,
                                        **sample(book, 0, diagnostic=True)))
    return dict(schema_version=1, fixture='synthetic_only',
                machine=dict(system=platform.system(), architecture=platform.machine(), cpu_count=os.cpu_count()),
                python=platform.python_version(), sizes=sizes, latencies_ms=latencies,
                repetitions=repetitions, samples=rows, medians=summarize(rows), diagnostics=diagnostics,
                area_names=list(m.AREAS), memory_fixture='empty_approved_store',
                sandbox_ancestor_adaptation=sandbox,
                timing='unprofiled; translator wall is union of request intervals; Ayvu is residual',
                area_units='profiled thread-seconds; self additive across threads, cumulative maxima non-additive')


def encode_report(result):
    """Keep machine data compact by row; long diagnostics remain in the JSON, not prose."""
    lines = ['{']
    items = sorted(result.items())
    for index, (key, value) in enumerate(items):
        suffix = ',' if index < len(items) - 1 else ''
        label = '  ' + json.dumps(key) + ': '
        if isinstance(value, list) and value and isinstance(value[0], dict):
            lines.append(label + '[')
            lines.extend('    ' + json.dumps(row, sort_keys=True) + (',' if i < len(value) - 1 else '')
                         for i, row in enumerate(value))
            lines.append('  ]' + suffix)
        else:
            lines.append(label + json.dumps(value, sort_keys=True) + suffix)
    return '\n'.join([*lines, '}']) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--quick', action='store_true')
    parser.add_argument('--repetitions', type=int, default=3)
    parser.add_argument('--sizes', type=int, nargs='+')
    parser.add_argument('--latencies-ms', type=float, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sandbox-ancestors', action='store_true',
                        help='research only: allow exact UID-65534 sandbox / and /tmp ancestors')
    args = parser.parse_args(argv)
    if args.repetitions < 1 or any(n < 1 or n > 500 for n in args.sizes or []):
        parser.error('repetitions must be positive; sizes must be between 1 and 500')
    if any(n < 0 or n > 1000 for n in args.latencies_ms or []):
        parser.error('latencies must be between 0 and 1000 ms')
    output = args.output.resolve()
    with tempfile.TemporaryDirectory(prefix='ayvu-native-synthetic-') as temporary:
        result = collect(Path(temporary), quick=args.quick, repetitions=args.repetitions,
                         sizes=args.sizes, latencies=args.latencies_ms, sandbox=args.sandbox_ancestors)
    output.write_text(encode_report(result), encoding='utf-8')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception:
        # A failure can carry private paths. Keep the command's diagnostic bounded.
        print('measurement_failed', file=sys.stderr)
        raise SystemExit(1) from None
