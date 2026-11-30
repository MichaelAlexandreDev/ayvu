"""A hot journal left by a crash is recovered by preparation, never mistaken for damage (#445)."""
from contextlib import closing
import sqlite3

from ayvu.knowledge.cache.schema import SchemaState, classify_cache, prepare_cache
from tests.support.sqlite_corruption import corrupt_table, safe_sqlite_paths  # noqa: F401
from tests.support.sqlite_hot_journal import leave_hot_journal


def _tables(path):
    with closing(sqlite3.connect(path)) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_a_hot_journal_is_partial_and_preparation_rolls_it_back(tmp_path, safe_sqlite_paths):
    path = tmp_path / "cache.v2.sqlite"
    prepare_cache(path)
    before = _tables(path)
    leave_hot_journal(path)
    assert classify_cache(path) is SchemaState.PARTIAL  # read-only classification leaves the journal alone
    assert path.with_name(path.name + "-journal").exists()
    prepare_cache(path)
    assert classify_cache(path) is SchemaState.V2
    assert _tables(path) == before and "crash_leftover" not in before  # the interrupted write was undone


def test_real_damage_is_still_corrupt(tmp_path, safe_sqlite_paths):
    path = tmp_path / "cache.v2.sqlite"
    prepare_cache(path)
    corrupt_table(path, "cache_entries_v2")
    assert classify_cache(path) is SchemaState.CORRUPT
