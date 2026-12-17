"""Read-only run admission checks cover all project stores within the VM budget."""
from contextlib import closing
import sqlite3

import pytest

from ayvu.projects import ProjectError
from tests.kernel.sqlite.sqlite_migrations_support import seeded
from tests.support.sqlite_corruption import corrupt_table


@pytest.mark.parametrize('table', ['provider_usage', 'provenance_records', 'job_artifacts',
                                   'translation_jobs', 'remote_egress_consents'])
def test_run_health_check_detects_damaged_pages_without_writes(tmp_path, table):
    from ayvu.projects.schema import check_project_database
    database = tmp_path / 'project.sqlite'
    seeded(database, 7)
    corrupt_table(database, table)
    before = database.read_bytes()
    with pytest.raises(ProjectError, match='^integrity_failed$'):
        check_project_database(database)
    assert database.read_bytes() == before
    assert not list(tmp_path.glob('*.sqlite-*'))


def test_run_health_check_uses_one_quick_scan_without_writes(tmp_path, monkeypatch):
    from ayvu.projects.schema import check_project_database
    database = tmp_path / 'project.sqlite'
    seeded(database, 7)
    before = database.read_bytes()
    statements = []
    original = sqlite3.connect

    def traced(*args, **kwargs):
        assert 'mode=ro' in args[0]
        connection = original(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', traced)
    check_project_database(database)
    assert statements.count('PRAGMA quick_check(1)') == 1
    assert not any('integrity_check' in sql or 'IMMEDIATE' in sql for sql in statements)
    assert database.read_bytes() == before


def test_run_health_check_keeps_the_five_second_cooperative_deadline(tmp_path, monkeypatch):
    from ayvu.projects.schema import check_project_database
    database = tmp_path / 'project.sqlite'
    seeded(database, 7)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute('CREATE TABLE payload(value)')
        connection.executemany('INSERT INTO payload VALUES (?)', [(i,) for i in range(2000)])
        connection.commit()
    now = [100.0]
    monkeypatch.setattr('ayvu.kernel.sqlite.migrations.time.monotonic', lambda: now[0])
    original = sqlite3.connect

    def trace(sql):
        if sql == 'PRAGMA quick_check(1)':
            now[0] = 106.0

    def traced(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_trace_callback(trace)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', traced)
    with pytest.raises(ProjectError, match='^deadline$'):
        check_project_database(database)
