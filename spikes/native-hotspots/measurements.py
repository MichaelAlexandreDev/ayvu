"""Thread-aware cProfile collection and explicitly non-additive area summaries."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import cache
import cProfile
import profile as python_profile
from pathlib import Path
import pstats
from threading import Lock
import sys
import time
from unittest.mock import patch

AREAS = ('html', 'chunking', 'strict_result', 'cache_sqlite', 'durable_sqlite',
         'approved_memory_similarity', 'scheduling', 'epub_zip', 'sqlite_shared',
         'translator_fake', 'other')


def area(filename, name):
    normalized = filename.replace('\\', '/')
    if filename in ('', '~') and name in (
            'execute', 'executemany', 'executescript', 'fetchone', 'fetchall', 'fetchmany',
            'connect', 'commit', 'rollback'):
        return 'sqlite_shared'
    if filename in ('', '~') and name in ('acquire', 'release', 'wait', 'allocate_lock'):
        return 'scheduling'
    if 'workload.py' in normalized and name == 'translate':
        return 'translator_fake'
    if 'sqlite' in normalized or 'sqlite' in name:
        if '/knowledge/cache/' in normalized:
            return 'cache_sqlite'
        if any(f'/{part}/' in normalized for part in ('projects', 'provenance', 'jobs', 'artifacts')):
            return 'durable_sqlite'
        return 'sqlite_shared'
    if '/knowledge/cache/' in normalized:
        return 'cache_sqlite'
    if any(f'/{part}/' in normalized for part in ('provenance', 'jobs', 'artifacts', 'projects')):
        return 'durable_sqlite'
    if '/knowledge/memory/' in normalized or 'memory_retrieval' in normalized:
        return 'approved_memory_similarity'
    if 'chunk' in normalized or name in ('split_text', 'split_chunks'):
        return 'chunking'
    if any(part in normalized for part in ('protection', 'strict', 'result_check', 'providers/service.py')):
        return 'strict_result'
    if any(part in normalized for part in ('scheduler', 'concurrent/futures', 'threading.py')):
        return 'scheduling'
    if any(part in normalized for part in ('zipfile', 'epub/archive', 'epub/reconstruction')):
        return 'epub_zip'
    if any(part in normalized for part in ('formats/epub', 'bs4/', 'html/', 'lxml')):
        return 'html'
    return 'other'


@cache
def _label_roots():
    import ayvu

    # Only the package and this spike keep their relative paths. A substring rule such as "after /ayvu/"
    # would keep private directories when a home or checkout is itself named ayvu.
    return (('ayvu', Path(ayvu.__file__).resolve().parent), ('spikes/native-hotspots', Path(__file__).resolve().parent))


def safe_function(key):
    filename, line, name = key
    # Never emit absolute paths, even for generated functions or installations.
    path = 'builtins' if filename in ('', '~') else Path(filename.replace('\\', '/')).name
    if filename not in ('', '~') and Path(filename).is_absolute():
        for prefix, root in _label_roots():
            try:
                path = f'{prefix}/{Path(filename).resolve().relative_to(root).as_posix()}'
                break
            except ValueError:
                continue
    # Code object names can include arbitrary dynamic values. Use identifier syntax only.
    name = name if name.replace('_', '').isalnum() else 'builtin_or_dynamic'
    return f'{path}:{line}:{name}'


def synthetic_frame(key):
    """Virtual roots and the disabled setprofile call are instrumentation, not product."""
    return key[0] == 'profile' or (key[0] in ('', '~') and key[2] == 'setprofile')


def summarize(stats, top):
    groups = {key: dict(self_seconds=0.0, max_function_cumulative_seconds=0.0,
                        calls=0, functions=0) for key in AREAS}
    functions = []
    for key, (primitive, calls, own, cumulative, callers) in stats.stats.items():
        if synthetic_frame(key):
            continue
        group = groups[area(key[0], key[2])]
        group['self_seconds'] += own
        group['max_function_cumulative_seconds'] = max(group['max_function_cumulative_seconds'], cumulative)
        group['calls'] += calls
        group['functions'] += 1
        functions.append(dict(function=safe_function(key), calls=calls,
                              self_seconds=own, cumulative_seconds=cumulative))
    return dict(areas=groups,
                top_self=sorted(functions, key=lambda row: row['self_seconds'], reverse=True)[:top],
                top_cumulative=sorted(functions, key=lambda row: row['cumulative_seconds'], reverse=True)[:top])


def new_profiler():
    if sys.version_info[:2] < (3, 12):
        return cProfile.Profile()
    profiler = python_profile.Profile(timer=time.perf_counter)
    dispatch, first = profiler.dispatcher, True

    def initial_return(frame, event, arg):
        nonlocal first
        # Monitoring-based Python delivers setprofile's return to the new profiler
        # when another thread is profiled. There was no matching call event.
        if first and event == 'c_return' and arg is sys.setprofile:
            first = False
            return
        first = False
        return dispatch(frame, event, arg)

    profiler.dispatcher = initial_return
    return profiler


def profiled(call, top=20):
    """Each submitted task owns a profile; coordinator waits are separately visible."""
    profiles, guard = [], Lock()
    original = ThreadPoolExecutor.submit
    # CPython 3.12+ cProfile uses a process-wide monitoring ID: concurrent instances
    # raise "Another profiling tool is already active". The stdlib fallback uses
    # per-thread sys.setprofile; it changes diagnostics only, never timing samples.

    def submit(executor, function, /, *args, **kwargs):
        def run():
            profile = new_profiler()
            try:
                return profile.runcall(lambda: function(*args, **kwargs))
            finally:
                # Finalize inside the task: profile leaves its disabling C call open
                # until stats creation, otherwise charging subsequent thread idle time.
                completed = pstats.Stats(profile)
                with guard:
                    profiles.append(completed)
        return original(executor, run)

    main = new_profiler()
    with patch.object(ThreadPoolExecutor, 'submit', submit):
        result = main.runcall(call)
    stats = pstats.Stats(main)
    for profile in profiles:
        stats.add(profile)
    return result, dict(worker_profiles=len(profiles), profiler=type(main).__module__, **summarize(stats, top))
