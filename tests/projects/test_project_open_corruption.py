"""Real project openers retain upgrade safety and defer routine page validation."""
from contextlib import closing
import sqlite3

import pytest

from ayvu.jobs import JobRequest, JobStoreError
from ayvu.projects import schema
from ayvu.artifacts import ArtifactStoreError
from ayvu.provenance import ProvenanceStoreError
from ayvu.projects.consent import RemoteConsentError
from ayvu.projects.usage import ProviderUsageError
from tests.kernel.sqlite.sqlite_migrations_support import seeded
from tests.support.sqlite_corruption import corrupt_table, safe_sqlite_paths  # noqa: F401

PROJECT = '10000000-0000-0000-0000-000000000001'
JOB = '20000000-0000-0000-0000-000000000001'
OPENERS = [
    ('job_repository', JobStoreError), ('artifact_service', ArtifactStoreError),
    ('provenance_repository', ProvenanceStoreError), ('remote_consents', RemoteConsentError),
    ('provider_usage', ProviderUsageError),
]


def open_store(kind, database, backups):
    if kind == 'artifact_service':
        return schema.open_artifact_service(database, backups, database.parent / 'artifacts', PROJECT)
    return getattr(schema, 'open_' + kind)(database, backups, PROJECT)


@pytest.mark.parametrize('kind,error', OPENERS)
def test_corrupt_upgrade_is_refused_before_backup_or_write(tmp_path, safe_sqlite_paths, kind, error):
    database, backups = tmp_path / 'project.sqlite', tmp_path / 'backups'
    seeded(database, 6)
    corrupt_table(database, 'translation_jobs')
    before = database.read_bytes()
    with pytest.raises(error, match='^integrity_failed$'):
        open_store(kind, database, backups)
    assert database.read_bytes() == before
    assert not backups.exists()
    assert not list(tmp_path.glob('*.sqlite-*'))


@pytest.mark.parametrize('kind,_error', OPENERS)
def test_corrupt_current_database_opens_but_page_reads_and_writes_fail_typed(
        tmp_path, safe_sqlite_paths, monkeypatch, kind, _error):
    database, backups = tmp_path / 'project.sqlite', tmp_path / 'backups'
    seeded(database, 7)
    schema.open_job_repository(database, backups, PROJECT, new_id=lambda: JOB).create(
        JobRequest(PROJECT, 'translate_epub', 2, 'sha256:' + 'a' * 64))
    corrupt_table(database, 'translation_jobs')
    before = database.read_bytes()
    statements = []
    original = sqlite3.connect

    def traced(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', traced)
    open_store(kind, database, backups)
    jobs = schema.open_job_repository(database, backups, PROJECT)
    assert not any('integrity_check' in sql.lower() for sql in statements)
    with pytest.raises(JobStoreError, match='^integrity_failed$'):
        jobs.get(JOB)
    with pytest.raises(JobStoreError, match='^integrity_failed$'):
        jobs.create(JobRequest(PROJECT, 'translate_epub', 2, 'sha256:' + 'a' * 64))
    assert database.read_bytes() == before
    assert not backups.exists()
    assert not list(tmp_path.glob('*.sqlite-*'))


def test_corrupt_fixture_preserves_schema_checks_but_sqlite_detects_the_damaged_page(tmp_path):
    from ayvu.kernel.sqlite import MigrationPlan, sqlite_failure_code
    database = tmp_path / 'synthetic.sqlite'
    seeded(database, 7)
    corrupt_table(database, 'translation_jobs')
    before = database.read_bytes()
    runner = schema.project_migration_runner()
    with closing(sqlite3.connect(database)) as connection:
        assert runner._schema_version(connection, MigrationPlan(tuple(range(1, 8)), 7)) == 7
        with pytest.raises(sqlite3.DatabaseError) as caught:
            connection.execute('SELECT * FROM translation_jobs').fetchall()
        assert sqlite_failure_code(caught.value) == 'integrity_failed'
        assert connection.execute('PRAGMA integrity_check(1)').fetchone() != ('ok',)
    assert database.read_bytes() == before
