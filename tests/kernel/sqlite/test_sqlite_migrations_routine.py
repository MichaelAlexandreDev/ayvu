"""Routine opens avoid scans; upgrades keep their stronger integrity boundary."""
from contextlib import closing
import sqlite3

import pytest

from ayvu.kernel.sqlite import SqliteMigration, SqliteMigrationRunner
from tests.kernel.sqlite.sqlite_migrations_support import seeded
from tests.support.sqlite_corruption import safe_sqlite_paths  # noqa: F401


@pytest.fixture
def trace(monkeypatch):
    statements = []
    original = sqlite3.connect

    def connect(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', connect)
    return statements


def test_current_migrate_checks_identity_and_ledger_without_integrity_scan(tmp_path, safe_sqlite_paths, trace):
    database = tmp_path / 'project.sqlite'
    seeded(database)
    trace.clear()
    result = SqliteMigrationRunner().migrate(database, tmp_path / 'backups')
    assert result.status == 'unchanged'
    sql = '\n'.join(trace).lower()
    assert 'integrity_check' not in sql
    for checked in ('user_version', 'application_id', 'ayvu_schema_migrations', 'checksum'):
        assert checked in sql
    assert not (tmp_path / 'backups').exists()


def test_upgrade_scans_before_writer_and_backup(tmp_path, safe_sqlite_paths, trace, monkeypatch):
    database = tmp_path / 'project.sqlite'
    seeded(database)
    trace.clear()
    original = sqlite3.Connection.backup

    class Connection(sqlite3.Connection):
        def backup(self, *args, **kwargs):
            trace.append('BACKUP_COPY')
            return original(self, *args, **kwargs)

    traced_connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, 'connect', lambda *a, **kw: traced_connect(*a, factory=Connection, **kw))
    runner = SqliteMigrationRunner((SqliteMigration(1), SqliteMigration(2, ('CREATE TABLE sample(x)',))))
    result = runner.migrate(database, tmp_path / 'backups')
    assert result.status == 'upgraded' and result.backup_verified
    scan = trace.index('PRAGMA integrity_check(1)')
    assert scan < trace.index('BEGIN IMMEDIATE') < trace.index('BACKUP_COPY')
    assert trace.index('BACKUP_COPY') < trace.index('CREATE TABLE sample(x)')


@pytest.mark.parametrize('size,budget,expected', [
    (0, 5, 5), (1024 * 1024, 5, 5.25), (4 * 1024 * 1024, 5, 6),
    (16 * 1024 * 1024, 5, 9), (40 * 1024 * 1024, 5, 15),
    (64 * 1024 * 1024, 5, 21), (128 * 1024 * 1024, 5, 30),
    (40 * 1024 * 1024, 25, 30), (64 * 1024 * 1024, 30, 30),
])
@pytest.mark.parametrize('started', [0.0, 1000.0])
def test_upgrade_deadline_table_with_injected_size_and_clock(size, budget, expected, started):
    runner = SqliteMigrationRunner(budget_seconds=budget)
    assert runner._upgrade_deadline(started, size) == started + expected
    assert runner.budget_seconds == budget and runner.busy_timeout == 0.5


def test_upgrade_propagates_extended_deadline_to_scan_backup_and_writes(tmp_path, safe_sqlite_paths, monkeypatch):
    database = tmp_path / 'project.sqlite'
    seeded(database)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute('CREATE TABLE payload(value BLOB)')
        connection.execute('INSERT INTO payload VALUES (zeroblob(8388608))')
        connection.commit()
    size = database.stat().st_size
    now = [100.0]
    monkeypatch.setattr('ayvu.kernel.sqlite.migrations.time.monotonic', lambda: now[0])
    original = sqlite3.connect
    deadlines = []

    def trace(sql):
        if sql == 'PRAGMA integrity_check(1)':
            now[0] = 106.0  # Beyond the routine budget, inside the upgrade allowance.

    def connect(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', connect)

    class Runner(SqliteMigrationRunner):
        def _connect(self, path, deadline, *, readonly):
            deadlines.append(deadline)
            return super()._connect(path, deadline, readonly=readonly)

    runner = Runner((SqliteMigration(1), SqliteMigration(2, ('CREATE TABLE sample(x)',))))
    result = runner.migrate(database, tmp_path / 'backups')
    assert result.status == 'upgraded', result
    assert deadlines[0] == 105.0
    assert len(deadlines) >= 5
    assert set(deadlines[1:]) == {100 + 5 + size / (4 * 1024 * 1024)}
