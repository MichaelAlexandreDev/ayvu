"""Synthetic SQLite page damage and real-path probing; never relax production checks."""
from contextlib import closing
import sqlite3

import pytest

from ayvu.kernel.sqlite import SqliteMigrationRunner


@pytest.fixture
def safe_sqlite_paths(tmp_path):
    directory = tmp_path / 'path-probe'
    directory.mkdir()
    result = SqliteMigrationRunner().migrate(directory / 'probe.sqlite', directory / 'backups')
    if result.error == 'unsafe_path':
        pytest.skip('sandbox ancestor ownership is refused by the real migration runner')
    assert result.ok, result


def corrupt_table(path, table):
    """Damage only a synthetic table's b-tree header, preserving schema and ledger pages."""
    with closing(sqlite3.connect(path)) as connection:
        page_size = connection.execute('PRAGMA page_size').fetchone()[0]
        root = connection.execute('SELECT rootpage FROM sqlite_schema WHERE name = ?', (table,)).fetchone()[0]
    assert root > 1
    with path.open('r+b') as stream:
        stream.seek((root - 1) * page_size)
        stream.write(b'\x00')  # Not a SQLite b-tree page type.
