from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
import sqlite3
from threading import Barrier, Event, Lock

import pytest

from ayvu.knowledge.memory.approved.model import MemoryConflictError, MemoryState, MemoryValueError, PipelineStage, TargetValue, ValueKind
from ayvu.provenance.model import ConfigurationRef
from tests.support.approved_memory_fixtures import PIN, SCOPES, final

from tests.knowledge.memory.approved.approved_memory_support import env


def test_provider_and_glossary_values_need_distinct_final_revisions_and_review(env):
    provider_value = TargetValue('Olá', ValueKind.PROVIDER_RESPONSE, PipelineStage.PROVIDER, PIN)
    provider = env.create(target=provider_value)
    with pytest.raises(MemoryValueError, match='^approval_requires_linguistic_final$'):
        env.approve(provider)
    final_revision = env.repo.derive(env.derivation(provider, target=final()))
    approved = env.approve(final_revision)
    glossary_pin = replace(PIN, glossary=ConfigurationRef('glossary', 'glossary:' + 'd' * 64))
    derived = env.repo.derive(env.derivation(approved, target=TargetValue(
        'Termo novo', ValueKind.GLOSSARY_DERIVED, PipelineStage.TERMINOLOGY_APPLIED, glossary_pin)))
    assert derived.state is MemoryState.MACHINE_CANDIDATE
    with pytest.raises(MemoryValueError, match='^approval_requires_linguistic_final$'):
        env.approve(derived, prior=approved)
    next_final = env.repo.derive(env.derivation(derived, target=final('Termo novo', glossary_pin)))
    replacement = env.approve(next_final, prior=approved)
    assert replacement.value.target.pin == glossary_pin
    assert env.repo.get(provider.revision_id, scopes=SCOPES).value.target == provider_value
    assert env.repo.get(approved.revision_id, scopes=SCOPES).state is MemoryState.SUPERSEDED


def _concurrent_replays(repositories, method, command):
    barrier = Barrier(2)

    def attempt(repository):
        barrier.wait(timeout=30)
        try:
            return getattr(repository, method)(command)
        except MemoryConflictError as error:
            if str(error) != 'concurrent_write':
                raise
            return None

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, repositories))
    # A writer may exhaust SQLite's wait under load. Once both attempts finish,
    # retry exactly that command, as the storage contract permits, without a race.
    return [result if result is not None else getattr(repository, method)(command)
            for repository, result in zip(repositories, results)]


def _zero_writer_wait(monkeypatch, database, connection_type=sqlite3.Connection):
    real_connect = sqlite3.connect

    def connect(path, *args, **kwargs):
        memory_connection = str(path).partition('?')[0] == database.as_uri()
        if memory_connection:
            kwargs['factory'] = connection_type
        connection = real_connect(path, *args, **kwargs)
        if memory_connection:
            # Only the test connection has a zero wait. A held lock then expires
            # its wait deterministically, without timing assertions or sleeps.
            connection.execute('PRAGMA busy_timeout=0')
        return connection

    monkeypatch.setattr(sqlite3, 'connect', connect)


def test_concurrent_idempotent_replay_creates_one_candidate_and_approval(env):
    repositories = (env.open(), env.open())
    create = env.creation()
    candidates = _concurrent_replays(repositories, 'create', create)
    assert candidates[0] == candidates[1]
    assert candidates[0].state is MemoryState.MACHINE_CANDIDATE
    review = env.review(candidates[0])
    results = _concurrent_replays(repositories, 'review', review)
    assert results[0] == results[1]
    assert results[0].state is MemoryState.APPROVED
    assert env.raw('SELECT COUNT(*) FROM tm_revisions') == [(1,)]
    assert env.raw('SELECT COUNT(*) FROM tm_events') == [(2,)]
    assert env.raw('SELECT revision_id FROM tm_approvals') == [(results[0].revision_id,)]
    assert env.raw('SELECT operation_id FROM tm_operations ORDER BY operation_id') == [
        (operation,) for operation in sorted((create.operation_id, review.operation_id))]


@pytest.mark.parametrize('method', ['create', 'review'])
def test_concurrent_replay_retries_exact_command_after_writer_wait_limit(env, monkeypatch, method):
    command = env.creation() if method == 'create' else env.review(env.create())
    repositories = (env.open(), env.open())
    locked, contender_finished, busy = Event(), Event(), Event()
    guard, attempts = Lock(), []

    class ContendedConnection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            if sql != 'BEGIN IMMEDIATE':
                return super().execute(sql, *args, **kwargs)
            with guard:
                number = len(attempts)
                attempts.append(number)
            if number == 0:
                cursor = super().execute(sql, *args, **kwargs)
                locked.set()
                assert contender_finished.wait(timeout=30)
                return cursor
            if number == 1:
                assert locked.wait(timeout=30)
                try:
                    return super().execute(sql, *args, **kwargs)
                except sqlite3.OperationalError as error:
                    assert error.sqlite_errorcode == sqlite3.SQLITE_BUSY
                    busy.set()
                    raise
                finally:
                    contender_finished.set()
            return super().execute(sql, *args, **kwargs)

    _zero_writer_wait(monkeypatch, env.database, ContendedConnection)
    results = _concurrent_replays(repositories, method, command)
    assert busy.is_set()
    assert results[0] == results[1]
    expected_state = MemoryState.MACHINE_CANDIDATE if method == 'create' else MemoryState.APPROVED
    assert results[0].state is expected_state
    assert env.raw('SELECT COUNT(*) FROM tm_revisions') == [(1,)]
    expected_events = 1 if method == 'create' else 2
    assert env.raw('SELECT COUNT(*) FROM tm_events') == [(expected_events,)]
    assert env.raw('SELECT COUNT(*) FROM tm_operations') == [(expected_events,)]
    assert env.raw('SELECT COUNT(*) FROM tm_approvals') == [(expected_events - 1,)]


@pytest.mark.parametrize('method', ['create', 'review'])
@pytest.mark.parametrize('boundary', ['begin', 'commit'])
def test_writer_wait_limit_rolls_back_and_exact_retry_converges(env, monkeypatch, method, boundary):
    command = env.creation() if method == 'create' else env.review(env.create())
    tables = ('tm_revisions', 'tm_events', 'tm_operations', 'tm_approvals')
    before = [env.raw('SELECT * FROM ' + table) for table in tables]
    _zero_writer_wait(monkeypatch, env.database)
    with closing(sqlite3.connect(env.database, isolation_level=None)) as holder:
        holder.execute('BEGIN IMMEDIATE' if boundary == 'begin' else 'BEGIN')
        if boundary == 'commit':
            # A real reader lets the command write all its rows but blocks COMMIT.
            holder.execute('SELECT * FROM tm_revisions').fetchall()
        with pytest.raises(MemoryConflictError, match='^concurrent_write$'):
            getattr(env.repo, method)(command)
        assert [env.raw('SELECT * FROM ' + table) for table in tables] == before
        holder.execute('ROLLBACK')
    result = getattr(env.repo, method)(command)
    assert getattr(env.open(), method)(command) == result
    assert env.raw('SELECT COUNT(*) FROM tm_revisions') == [(1,)]
    expected_events = 1 if method == 'create' else 2
    assert env.raw('SELECT COUNT(*) FROM tm_events') == [(expected_events,)]
    assert env.raw('SELECT COUNT(*) FROM tm_operations') == [(expected_events,)]
    assert env.raw('SELECT COUNT(*) FROM tm_approvals') == [(expected_events - 1,)]
