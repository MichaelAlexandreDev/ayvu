from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest

from ayvu.jobs.model import JobRequest, JobState, JobStoreError
from ayvu.artifacts.store import ARTIFACT_SCHEMA_STATEMENTS
from ayvu.jobs.store import JOB_SCHEMA_STATEMENTS
from ayvu.provenance.store import PROVENANCE_SCHEMA_STATEMENTS
from ayvu.projects.consent import REMOTE_CONSENT_SCHEMA_STATEMENTS
from ayvu.projects.usage import PROVIDER_USAGE_OPERATION_STATEMENTS, PROVIDER_USAGE_SCHEMA_STATEMENTS
from ayvu.projects.schema import PROJECT_MIGRATIONS, open_job_repository, project_migration_runner
from ayvu.projects.store import ProjectJsonRepository, build_project_request
from ayvu.kernel.sqlite import APPLICATION_ID, SqliteMigrationRunner
from tests.support.paths import PROJECT_ROOT, TESTS_ROOT

FIXTURES = TESTS_ROOT / 'fixtures' / 'migrations'
PROJECT = str(UUID(int=1))
V2_CHECKSUM = 'bb8de968c66ff715f48f6fd763be29a553fd4c6a49b14c702dc07b1dabe5e5d9'
V3_CHECKSUM = '936a09b9b40fa9d20d8687672b2dec067844c991747363be9d78b2a233b8a008'
V4_CHECKSUM = 'f863172375c8ceceff484d694e2102c9a975f2041e198f73cb39bf3c23f7af28'
V5_CHECKSUM = 'c937e0d775e59fa9fed01f2c8946702c7998f43c18f7299fede1f9ab40d02208'
V6_CHECKSUM = '10a9047e8e23e7f70496c1603b75fdff1c1980b79810fdf0e22fc35b1af21fdc'
V7_CHECKSUM = 'f43fcb941df31c20e496c5e90f34c2d4aed4531c61c34e3f0b7f0a36326be576'


def seeded(path, version):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript((FIXTURES / f'version-{version}.sql').read_text())


def schema(path):
    with closing(sqlite3.connect(path)) as connection:
        return (connection.execute('PRAGMA user_version').fetchone()[0],
                connection.execute('PRAGMA application_id').fetchone()[0],
                connection.execute('SELECT type, name, sql FROM sqlite_schema ORDER BY type, name').fetchall(),
                connection.execute('SELECT version, checksum FROM ayvu_schema_migrations ORDER BY version').fetchall())


def request():
    return JobRequest(PROJECT, 'translate_epub', 1, 'sha256:' + 'a' * 64)


def test_registry_history_is_ordered_and_released_steps_are_frozen():
    assert [step.version for step in PROJECT_MIGRATIONS] == [1, 2, 3, 4, 5, 6, 7]
    assert PROJECT_MIGRATIONS[0].statements == ()
    assert PROJECT_MIGRATIONS[1].statements == JOB_SCHEMA_STATEMENTS
    # A failure here means a released migration was edited. Add a new version instead.
    assert PROJECT_MIGRATIONS[1].checksum == V2_CHECKSUM
    assert PROJECT_MIGRATIONS[2].statements == ARTIFACT_SCHEMA_STATEMENTS
    assert PROJECT_MIGRATIONS[2].checksum == V3_CHECKSUM
    assert PROJECT_MIGRATIONS[3].statements == PROVENANCE_SCHEMA_STATEMENTS
    assert PROJECT_MIGRATIONS[3].checksum == V4_CHECKSUM
    assert PROJECT_MIGRATIONS[4].statements == REMOTE_CONSENT_SCHEMA_STATEMENTS
    assert PROJECT_MIGRATIONS[4].checksum == V5_CHECKSUM
    assert PROJECT_MIGRATIONS[5].statements == PROVIDER_USAGE_SCHEMA_STATEMENTS
    assert PROJECT_MIGRATIONS[5].checksum == V6_CHECKSUM
    assert PROJECT_MIGRATIONS[6].statements == PROVIDER_USAGE_OPERATION_STATEMENTS
    assert PROJECT_MIGRATIONS[6].checksum == V7_CHECKSUM


def test_default_runner_keeps_its_infrastructure_only_registry():
    assert [step.version for step in SqliteMigrationRunner().registry] == [1]


def test_fresh_bootstrap_reaches_the_released_schema_and_is_idempotent(tmp_path):
    path, backups = tmp_path / 'project.sqlite', tmp_path / 'backups'
    runner = project_migration_runner()
    first = runner.migrate(path, backups)
    assert first.ok and first.status == 'created' and first.applied == (1, 2, 3, 4, 5, 6, 7)
    original = path.read_bytes()
    assert runner.migrate(path, backups).status == 'unchanged'
    assert path.read_bytes() == original and not backups.exists()
    version, application, objects, ledger = schema(path)
    assert (version, application) == (7, APPLICATION_ID)
    assert {name for _, name, _ in objects} >= {
        'ayvu_schema_migrations', 'translation_jobs', 'translation_jobs_by_project_state', 'translation_jobs_immutable',
        'job_artifacts', 'job_artifacts_one_active', 'job_artifacts_by_state', 'job_artifacts_immutable',
        'provenance_records', 'provenance_parents', 'provenance_artifacts', 'provenance_artifacts_by_artifact',
        'provenance_records_no_update', 'provenance_records_no_delete', 'provenance_parents_no_update',
        'provenance_parents_no_delete', 'provenance_artifacts_no_update', 'provenance_artifacts_no_delete',
        'remote_egress_consents', 'provider_usage', 'provider_usage_by_job',
        'provider_usage_operation_insert', 'provider_usage_operation_update',
    }
    assert ledger[1:] == [(2, V2_CHECKSUM), (3, V3_CHECKSUM), (4, V4_CHECKSUM), (5, V5_CHECKSUM), (6, V6_CHECKSUM),
                          (7, V7_CHECKSUM)]


def test_released_fixture_matches_a_fresh_bootstrap_and_needs_no_migration(tmp_path):
    fresh, released = tmp_path / 'fresh.sqlite', tmp_path / 'released.sqlite'
    assert project_migration_runner().migrate(fresh, tmp_path / 'fresh-backups').ok
    seeded(released, 7)
    assert schema(released) == schema(fresh)
    result = project_migration_runner().migrate(released, tmp_path / 'backups')
    assert result.ok and result.status == 'unchanged'


@pytest.mark.parametrize('prior', [0, 1, 2, 3, 4, 5, 6])
def test_each_prior_version_upgrades_with_a_verified_backup(tmp_path, prior):
    path, backups = tmp_path / 'project.sqlite', tmp_path / 'backups'
    seeded(path, prior)
    before = schema(path) if prior else None
    result = project_migration_runner().migrate(path, backups)
    assert result.ok and result.status == 'upgraded' and result.to_version == 7 and result.backup_verified
    with closing(sqlite3.connect(backups / result.backup_name)) as snapshot:
        assert snapshot.execute('PRAGMA user_version').fetchone()[0] == prior
    if prior:
        assert schema(backups / result.backup_name) == before
    fresh = tmp_path / 'fresh.sqlite'
    assert project_migration_runner().migrate(fresh, tmp_path / 'fresh-backups').ok
    assert schema(path) == schema(fresh)


def test_upgrade_from_v1_then_jobs_work_end_to_end(tmp_path):
    path, backups = tmp_path / 'project.sqlite', tmp_path / 'backups'
    seeded(path, 1)
    repository = open_job_repository(path, backups, PROJECT)
    job = repository.create(request())
    assert repository.get(job.job_id).job.state is JobState.QUEUED
    assert len(list(backups.iterdir())) == 1


def test_infrastructure_only_runner_refuses_a_job_schema_database_unchanged(tmp_path):
    path, backups = tmp_path / 'project.sqlite', tmp_path / 'backups'
    assert project_migration_runner().migrate(path, backups).ok
    before = path.read_bytes()
    result = SqliteMigrationRunner().migrate(path, backups)
    assert not result.ok and result.error == 'newer_schema'
    assert path.read_bytes() == before


def test_open_job_repository_reports_a_failed_migration_as_a_typed_error(tmp_path):
    path = tmp_path / 'project.sqlite'
    path.write_bytes(b'not a sqlite database: private-canary')
    with pytest.raises(JobStoreError) as caught:
        open_job_repository(path, tmp_path / 'backups', PROJECT)
    assert str(caught.value) == 'integrity_failed'
    assert path.read_bytes() == b'not a sqlite database: private-canary'


def test_real_project_boundary_preserves_manifest_source_and_cache(tmp_path):
    source = tmp_path / 'source.epub'
    source.write_bytes(b'synthetic-original')
    projects = ProjectJsonRepository(tmp_path / 'processing')
    project = projects.create(build_project_request(source, source='en', target='pt'))
    paths = projects.resolve_database_paths(project.project_id)
    manifest = paths.database.with_name('project.json')
    before = manifest.read_bytes()

    jobs = open_job_repository(paths.database, paths.backups, project.project_id)
    job = jobs.create(JobRequest(project.project_id, 'translate_epub', 1, 'sha256:' + 'a' * 64))

    assert jobs.get(job.job_id).job == job
    assert manifest.read_bytes() == before
    assert source.read_bytes() == b'synthetic-original'
    assert projects.load(project.project_id) == project


def test_documented_snapshot_verifier_accepts_the_current_schema(tmp_path):
    path = tmp_path / 'snapshot.sqlite'
    seeded(path, 7)
    document = PROJECT_ROOT / 'docs' / 'architecture' / 'modules' / 'projects-storage.md'
    script = document.read_text().split("<<'PY'\n", 1)[1].split('\nPY\n', 1)[0]
    result = subprocess.run([sys.executable, '-O', '-c', script, str(path)],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0
    assert 'Snapshot integrity and ledger OK; version 7' in result.stdout


def test_jobs_created_at_version_two_survive_the_artifact_upgrade(tmp_path):
    path, backups = tmp_path / 'project.sqlite', tmp_path / 'backups'
    seeded(path, 2)
    registry_at_two = SqliteMigrationRunner(PROJECT_MIGRATIONS[:2])
    from ayvu.jobs.store import SqliteJobRepository
    job = SqliteJobRepository(registry_at_two, path, PROJECT).create(request())
    jobs = open_job_repository(path, backups, PROJECT)
    assert jobs.get(job.job_id).job == job


def test_open_artifact_service_reports_a_failed_migration_as_a_typed_error(tmp_path):
    from ayvu.artifacts.model import ArtifactStoreError
    from ayvu.projects.schema import open_artifact_service
    path = tmp_path / 'project.sqlite'
    path.write_bytes(b'not a sqlite database: private-canary')
    with pytest.raises(ArtifactStoreError) as caught:
        open_artifact_service(path, tmp_path / 'backups', tmp_path / 'artifacts', PROJECT)
    assert str(caught.value) == 'integrity_failed'


def test_open_provenance_repository_reports_a_failed_migration_as_a_typed_error(tmp_path):
    from ayvu.projects.schema import open_provenance_repository
    from ayvu.provenance.model import ProvenanceStoreError
    path = tmp_path / 'project.sqlite'
    path.write_bytes(b'not a sqlite database: private-canary')
    with pytest.raises(ProvenanceStoreError) as caught:
        open_provenance_repository(path, tmp_path / 'backups', PROJECT)
    assert str(caught.value) == 'integrity_failed'
