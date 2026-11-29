"""Conservative, pure selection of existing execution presets from synthetic probes."""
from dataclasses import dataclass, replace

from ..kernel import PERFORMANCE_PROFILES, PerformanceProfile


@dataclass(frozen=True)
class BenchmarkLevel:
    workers: int
    median_seconds: float
    maximum_seconds: float
    failures: int
    requests_per_second: float
    # Probes that ran out of the benchmark's per-call time: a slow translator, not a broken one.
    timeouts: int = 0


@dataclass(frozen=True)
class PerformanceChoice:
    profile: PerformanceProfile
    reason: str
    throughput_ratio: float = 1.0


def performance_levels(max_workers: int, translation_memory: bool = False) -> tuple[int, ...]:
    ceiling = min(max_workers, PERFORMANCE_PROFILES['high'].workers)
    if translation_memory:
        ceiling = PERFORMANCE_PROFILES['standard'].workers
    return tuple(n for n in (1, 2, 4) if n <= ceiling)


def choose_performance(levels, max_workers: int, *, translation_memory: bool = False,
                       exhausted: bool = False) -> PerformanceChoice:
    low, standard, high = (PERFORMANCE_PROFILES[name] for name in ('low', 'standard', 'high'))
    if exhausted:
        return PerformanceChoice(low, 'budget')
    if not levels or any(level.failures for level in levels):
        return PerformanceChoice(low, 'failure')
    if any(level.timeouts for level in levels):
        return PerformanceChoice(low, 'timeout')
    sequential = levels[0]
    # The standard retry patience is also the upper bound for a healthy sequential probe.
    if sequential.median_seconds >= standard.retry_backoff_max:
        return PerformanceChoice(low, 'slow')
    selected, previous = standard, sequential
    allowed = performance_levels(max_workers, translation_memory)
    for level in levels[1:]:
        if level.workers not in allowed:
            break
        if (level.requests_per_second < previous.requests_per_second * 1.3
                or level.maximum_seconds > sequential.maximum_seconds * 3):
            break
        selected, previous = replace(high, workers=level.workers), level
    ratio = previous.requests_per_second / sequential.requests_per_second
    return PerformanceChoice(selected, 'measured', ratio)
