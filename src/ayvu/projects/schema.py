"""The production schema history of the project database.

Each step's SQL stays with its owning module; this registry only orders them.
Released steps are immutable: a schema change is always a new version.
"""
from __future__ import annotations

from pathlib import Path

from ..artifacts import ArtifactStoreError
from ..artifacts import ArtifactPayloadStore, ArtifactService
from ..artifacts.store import ARTIFACT_SCHEMA_STATEMENTS, ArtifactFileOps, LocalArtifactPayloads, SqliteArtifactRepository
from ..jobs import JobStoreError
from ..jobs.store import JOB_SCHEMA_STATEMENTS, SqliteJobRepository
from ..provenance import ProvenanceStoreError
from ..provenance.store import PROVENANCE_SCHEMA_STATEMENTS, SqliteProvenanceRepository
from ..kernel.sqlite import SqliteMigration, SqliteMigrationRunner
from .consent import REMOTE_CONSENT_SCHEMA_STATEMENTS, RemoteConsentError, SqliteRemoteConsentRepository
from .turns import ProjectDatabaseTurns, TurnTakingRunner
from .usage import (
    PROVIDER_USAGE_OPERATION_STATEMENTS, PROVIDER_USAGE_SCHEMA_STATEMENTS, ProviderUsageError, SqliteProviderUsageRepository,
)

PROJECT_MIGRATIONS = (
    SqliteMigration(1),
    SqliteMigration(2, JOB_SCHEMA_STATEMENTS),
    SqliteMigration(3, ARTIFACT_SCHEMA_STATEMENTS),
    SqliteMigration(4, PROVENANCE_SCHEMA_STATEMENTS),
    SqliteMigration(5, REMOTE_CONSENT_SCHEMA_STATEMENTS),
    SqliteMigration(6, PROVIDER_USAGE_SCHEMA_STATEMENTS),
    SqliteMigration(7, PROVIDER_USAGE_OPERATION_STATEMENTS),
)


def project_migration_runner(*, busy_timeout: float = 0.5,
                             turns: ProjectDatabaseTurns | None = None) -> SqliteMigrationRunner | TurnTakingRunner:
    """``busy_timeout`` lets concurrent document workers wait longer for the shared project database;
    with ``turns``, every connection of the run waits its turn in-process instead (``projects.turns``)."""
    runner = SqliteMigrationRunner(PROJECT_MIGRATIONS, busy_timeout=busy_timeout)
    return runner if turns is None else turns.runner(runner)


def open_job_repository(database: Path, backups: Path, project_id: str, *, busy_timeout: float = 0.5,
                        turns: ProjectDatabaseTurns | None = None, **factories) -> SqliteJobRepository:
    """Bootstrap or upgrade the database explicitly, then expose its jobs.

    ``factories`` are the optional clock/new_id/new_token of the repository.
    """
    runner = project_migration_runner(busy_timeout=busy_timeout, turns=turns)
    result = runner.migrate(database, backups)
    if not result.ok:
        raise JobStoreError(result.error or "io")
    return SqliteJobRepository(runner, database, project_id, **factories)


def open_artifact_service(database: Path, backups: Path, artifact_root: Path, project_id: str, *,
                          ops: ArtifactFileOps | None = None, payloads: ArtifactPayloadStore | None = None,
                          busy_timeout: float = 0.5, turns: ProjectDatabaseTurns | None = None,
                          **factories) -> ArtifactService:
    """Bootstrap or upgrade the database explicitly, then expose the project's artifacts.

    ``factories`` are the optional clock/new_id of the repository. ``payloads`` replaces the project's
    own files, for an output the user chose. ``ops`` then belongs to that store, not to this call.
    """
    runner = project_migration_runner(busy_timeout=busy_timeout, turns=turns)
    result = runner.migrate(database, backups)
    if not result.ok:
        raise ArtifactStoreError(result.error or "io")
    repository = SqliteArtifactRepository(runner, database, project_id, **factories)
    return ArtifactService(repository, payloads or LocalArtifactPayloads(artifact_root, ops=ops))


def open_provenance_repository(database: Path, backups: Path, project_id: str, *, busy_timeout: float = 0.5,
                               turns: ProjectDatabaseTurns | None = None, **factories) -> SqliteProvenanceRepository:
    """Bootstrap or upgrade the database explicitly, then expose the project's lineage.

    ``factories`` are the optional clock/new_id of the repository.
    """
    runner = project_migration_runner(busy_timeout=busy_timeout, turns=turns)
    result = runner.migrate(database, backups)
    if not result.ok:
        raise ProvenanceStoreError(result.error or "io")
    return SqliteProvenanceRepository(runner, database, project_id, **factories)


def open_remote_consents(database: Path, backups: Path, project_id: str, **factories) -> SqliteRemoteConsentRepository:
    """Bootstrap or upgrade the database explicitly, then expose the project's remote egress consents.

    ``factories`` is the optional clock of the repository.
    """
    runner = project_migration_runner()
    result = runner.migrate(database, backups)
    if not result.ok:
        raise RemoteConsentError(result.error or "io")
    return SqliteRemoteConsentRepository(runner, database, project_id, **factories)


def open_provider_usage(database: Path, backups: Path, project_id: str, *, busy_timeout: float = 0.5,
                        turns: ProjectDatabaseTurns | None = None, **factories) -> SqliteProviderUsageRepository:
    """Bootstrap or upgrade the database explicitly, then expose the project's provider usage.

    ``factories`` is the optional clock of the repository.
    """
    runner = project_migration_runner(busy_timeout=busy_timeout, turns=turns)
    result = runner.migrate(database, backups)
    if not result.ok:
        raise ProviderUsageError(result.error or "io")
    return SqliteProviderUsageRepository(runner, database, project_id, **factories)
