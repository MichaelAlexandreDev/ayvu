"""Bounded synthetic provider measurements without book, cache or provenance ports."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from statistics import median

from .performance import BenchmarkLevel, choose_performance, performance_levels


# Fixed synthetic Ayvu prose; no book, glossary, reader note or work profile enters a probe.
SYNTHETIC_TEXT = (
    'The morning light reached the quiet garden. A traveller opened the wooden gate and watched '
    'the leaves move in the wind. Near the path, a small bird rested beside a bowl of water. '
    'The traveller sat down, listened to the distant river, and waited for a friend to arrive. '
) * 4 + '__AYVU_TAG_0__sample__AYVU_TAG_1__ __AYVU_PROTECTED_0__'


@dataclass(frozen=True)
class BenchmarkRun:
    levels: tuple[BenchmarkLevel, ...]
    exhausted: bool


def _sample(probe, clock):
    started = clock()
    try:
        succeeded = probe()
    except Exception:
        succeeded = False
    return max(clock() - started, 0.000001), not succeeded


def measure_performance(probe, max_workers, *, clock, deadline, translation_memory=False) -> BenchmarkRun:
    """Three sequential samples, then one wave at each admissible concurrency.

    ``probe`` owns the transport budget, including discovery, retries and LLM fallbacks.
    The injected monotonic clock measures both call latency and complete wave throughput.
    """
    levels = []
    for workers in performance_levels(max_workers, translation_memory):
        if clock() >= deadline:
            return BenchmarkRun(tuple(levels), True)
        started = clock()
        if workers == 1:
            samples = []
            for _ in range(3):
                if clock() >= deadline:
                    return BenchmarkRun(tuple(levels), True)
                samples.append(_sample(probe, clock))
                if samples[-1][1]:
                    break
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(_sample, probe, clock) for _ in range(workers)]
                samples = [future.result() for future in futures]
        elapsed = max(clock() - started, 0.000001)
        failures = sum(failed for _, failed in samples)
        levels.append(BenchmarkLevel(workers, median(t for t, _ in samples),
                                     max(t for t, _ in samples), failures, (len(samples) - failures) / elapsed))
        if clock() >= deadline:
            return BenchmarkRun(tuple(levels), True)
        if failures:
            break
        choice = choose_performance(levels, max_workers, translation_memory=translation_memory)
        if choice.reason == 'slow' or choice.profile.workers != workers:
            break
    return BenchmarkRun(tuple(levels), False)
