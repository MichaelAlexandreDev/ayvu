"""Synthetic fixtures through repository APIs, confined to a disposable workspace."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from uuid import UUID, uuid4

from ayvu.artifacts import ArtifactRequest, ArtifactService
from ayvu.artifacts.store import LocalArtifactPayloads, SqliteArtifactRepository
from ayvu.jobs import JobRequest, JobState
from ayvu.jobs.store import SqliteJobRepository
from ayvu.kernel import LanguagePair
from ayvu.kernel.sqlite import SqliteMigrationRunner
from ayvu.knowledge.memory.approved import (
    MemoryScope, MemorySource, MemoryState, PipelinePin, PipelineStage, ScopeKind, ValueKind, search_key,
)
from ayvu.knowledge.memory.approved.service import Candidate, CreateCandidate, ReviewRevision, TargetValue
from ayvu.knowledge.memory.approved.store import MEMORY_MIGRATIONS, SqliteApprovedMemoryRepository
from ayvu.projects.schema import PROJECT_MIGRATIONS
from ayvu.projects.usage import SqliteProviderUsageRepository
from ayvu.providers import UsageRecord
from ayvu.provenance import ActorKind, ConfigurationRef, ProducerIdentity, ProvenanceRequest, SourceKind, SubjectRef
from ayvu.provenance.store import SqliteProvenanceRepository

PROJECT = str(UUID(int=1))
NOW = datetime(2026, 11, 1, tzinfo=UTC)
PRODUCER = ProducerIdentity('synthetic', 'synthetic', 'epub@1', 'synthetic@1')
PIN = PipelinePin(*(ConfigurationRef(kind, kind + ':' + 'a' * 64)
                    for kind in ('pipeline', 'profile', 'glossary')))
REGISTRIES = {'project': PROJECT_MIGRATIONS, 'memory': MEMORY_MIGRATIONS}


def require_ok(result):
    if not result.ok:
        raise RuntimeError(result.error)
    return result


class ProjectHistory:
    def __init__(self, root, version=None):
        self.root = root
        root.mkdir(mode=0o700)
        registry = PROJECT_MIGRATIONS[:version]
        self.runner = SqliteMigrationRunner(registry)
        self.database = root / 'project.sqlite'
        require_ok(self.runner.migrate(self.database, root / 'backups', target_version=len(registry)))
        self.jobs = SqliteJobRepository(self.runner, self.database, PROJECT, clock=lambda: NOW)
        self.provenance = SqliteProvenanceRepository(self.runner, self.database, PROJECT, clock=lambda: NOW)
        self.artifacts = ArtifactService(SqliteArtifactRepository(self.runner, self.database, PROJECT,
                                        clock=lambda: NOW), LocalArtifactPayloads(root / 'artifacts'))
        self.usage = SqliteProviderUsageRepository(self.runner, self.database, PROJECT, clock=lambda: NOW)
        self.usage_supported = len(registry) >= 7

    def job(self, number):
        fingerprint = 'sha256:' + hashlib.sha256(str(number).encode()).hexdigest()
        job = self.jobs.create(JobRequest(PROJECT, 'translate_epub', 2, fingerprint))
        for state in (JobState.PREFLIGHT, JobState.RUNNING):
            job = self.jobs.transition(job.job_id, state, expected_revision=job.revision)
        return job, fingerprint

    def evidence(self, job_id, operation, **fields):
        return self.provenance.append(ProvenanceRequest(
            PROJECT, job_id, operation, ActorKind.SYSTEM, SourceKind.PIPELINE, PRODUCER, **fields))

    def populate(self, count):
        for number in range(count):
            job, fingerprint = self.job(number)
            token = self.jobs.acquire_lease(job.job_id, timedelta(hours=1)).lease.owner_token
            parent = self.evidence(job.job_id, 'extract')
            artifacts = []
            for role in ('translated_document', 'translation_report'):
                artifact = self.artifacts.publish(ArtifactRequest(PROJECT, job.job_id, role,
                    'publish', 1, fingerprint), (b'Synthetic payload. ' * 64,), owner_token=token)
                artifacts.append(artifact.artifact_id)
            self.evidence(job.job_id, 'publish', parents=(parent.record_id,), artifacts=tuple(artifacts))
            if self.usage_supported:
                self.usage.record_many(tuple(UsageRecord(str(uuid4()), job.job_id, 'synthetic-document',
                    f'unit-{unit}', 'synthetic', 'synthetic', 800, 140, 200, 200, None, None, None, None)
                    for unit in range(8)))
            for state in (JobState.COMPLETED, JobState.VALIDATING, JobState.VALIDATED):
                job = self.jobs.transition(job.job_id, state, expected_revision=job.revision)
        return {'jobs': count, 'artifacts': 2 * count, 'provenance': 2 * count,
                'usage': 8 * count if self.usage_supported else 0,
                'usage_omitted': not self.usage_supported}


def populate_memory(root, count, version):
    root.mkdir(mode=0o700)
    project = ProjectHistory(root / 'evidence')
    job, _ = project.job(0)
    database = root / 'memory.sqlite'
    runner = SqliteMigrationRunner(MEMORY_MIGRATIONS[:version])
    require_ok(runner.migrate(database, root / 'backups', target_version=version))
    scope = MemoryScope(ScopeKind.PROJECT, PROJECT)
    memory = SqliteApprovedMemoryRepository(runner, database, allowed_scopes=frozenset({scope}),
                                            provenance={PROJECT: project.provenance})
    for number in range(count):
        create_memory_entry(project, job.job_id, memory, scope, number)
    return database, {'approved_entries': count, 'provenance': 2 * count}


def create_memory_entry(project, job_id, memory, scope, number):
    digest = hashlib.sha256(str(number).encode()).hexdigest()
    text = f'Synthetic paragraph {number}. ' + 'A reader sees this generated sentence. ' * 8
    source = MemorySource(PROJECT, 'doc:v1:' + 'a' * 64, 'rev:v1:' + 'b' * 64,
                          'unit:v1:' + digest, 'scd:v1:' + digest, text, search_key(text))
    target = TargetValue(f'Synthetic reviewed target {number}. ' * 8,
                         ValueKind.LINGUISTIC_FINAL, PipelineStage.LINGUISTIC_FINAL, PIN)
    operation = str(uuid4())
    subject = SubjectRef('content_unit', 1, source.unit_id)
    evidence = project.evidence(job_id, 'tm_create', subject=subject, operation_id=operation,
                                configuration_refs=PIN.references)
    revision = memory.create(CreateCandidate(operation, Candidate(source, LanguagePair('en', 'pt-br'),
                              target, scope, evidence.record_id)))
    operation = str(uuid4())
    request = ProvenanceRequest(PROJECT, job_id, 'tm_approve', ActorKind.HUMAN, SourceKind.HUMAN,
        PRODUCER, subject=subject, operation_id=operation, configuration_refs=PIN.references,
        parents=(evidence.record_id,))
    evidence = project.provenance.append(request)
    memory.review(ReviewRevision(operation, revision.revision_id, revision.event.version, scope,
                                 evidence.record_id, MemoryState.APPROVED, target))


class Workspace:
    """Database names are derived beneath this owned root, or the caller's opt-in fixture cache."""
    def __init__(self, root, cache=None):
        self.root = root
        self.cache = cache
        self.sequence = 0

    def directory(self):
        self.sequence += 1
        path = self.root / f'case-{self.sequence:05d}'
        path.mkdir(mode=0o700)
        return path

    def fixture(self, kind, size, version):
        """Build one fixture, or reuse the copy an earlier run left in the fixture cache."""
        if self.cache is None:
            return self.build(kind, size, version)
        stored = self.cache / f'{kind}-{size}-v{version}.sqlite'
        recorded = stored.with_suffix('.json')
        if stored.is_file() and recorded.is_file():
            return stored, json.loads(recorded.read_text(encoding='utf-8'))
        database, population = self.build(kind, size, version)
        self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(database, stored)
        recorded.write_text(json.dumps(population, sort_keys=True), encoding='utf-8')
        return stored, population

    def build(self, kind, size, version):
        directory = self.directory()
        if kind == 'project':
            project = ProjectHistory(directory / 'history', version)
            return project.database, project.populate(size)
        return populate_memory(directory / 'approved', size, version)


@contextmanager
def workspace(parent=None, cache=None):
    with tempfile.TemporaryDirectory(prefix='ayvu-migration-synthetic-', dir=parent) as temporary:
        yield Workspace(Path(temporary).resolve(), cache)
