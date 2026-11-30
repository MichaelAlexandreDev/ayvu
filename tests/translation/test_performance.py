"""Automatic tuning decisions use observations, never the wall clock."""
import pytest

from ayvu.translation import BenchmarkLevel, choose_performance, performance_levels


def level(workers, throughput, maximum=1.0, failures=0, median=1.0, timeouts=0):
    return BenchmarkLevel(workers, median, maximum, failures, throughput, timeouts)


@pytest.mark.parametrize('cap,memory,expected', [(1, False, (1,)), (2, False, (1, 2)),
                                               (4, False, (1, 2, 4)), (4, True, (1,))])
def test_levels_never_raise_provider_or_memory_ceiling(cap, memory, expected):
    assert performance_levels(cap, memory) == expected


@pytest.mark.parametrize('levels,cap,memory,exhausted,name,workers,reason', [
    ([level(1, 1)], 1, False, False, 'standard', 1, 'measured'),
    ([level(1, 1), level(2, 1.2), level(4, 3)], 4, False, False, 'standard', 1, 'measured'),
    ([level(1, 1), level(2, 1.3), level(4, 2)], 4, False, False, 'high', 4, 'measured'),
    ([level(1, 1), level(2, 1.3), level(4, 2)], 2, False, False, 'high', 2, 'measured'),
    ([level(1, 1), level(2, 1.5), level(4, 3, maximum=3.1)], 4, False, False, 'high', 2, 'measured'),
    ([level(1, 1), level(2, 2, failures=1)], 4, False, False, 'low', 1, 'failure'),
    ([level(1, 0, timeouts=1)], 4, False, False, 'low', 1, 'timeout'),
    ([level(1, 0, failures=1, timeouts=1)], 4, False, False, 'low', 1, 'failure'),
    ([level(1, 0.1, maximum=9, median=9)], 4, False, False, 'low', 1, 'slow'),
    ([level(1, 1)], 4, False, True, 'low', 1, 'budget'),
    ([level(1, 1), level(2, 2), level(4, 4)], 1, False, False, 'standard', 1, 'measured'),
    ([level(1, 1), level(2, 2), level(4, 4)], 4, True, False, 'standard', 1, 'measured'),
    ([], 4, False, False, 'low', 1, 'failure'),
])
def test_choice_table(levels, cap, memory, exhausted, name, workers, reason):
    choice = choose_performance(levels, cap, translation_memory=memory, exhausted=exhausted)
    assert (choice.profile.name, choice.profile.workers, choice.reason) == (name, workers, reason)
