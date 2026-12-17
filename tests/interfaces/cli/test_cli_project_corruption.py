"""Damaged project pages stop translation and resume before provider work (#448)."""
from contextlib import closing
import sqlite3

import pytest

from ayvu.composition.cli import _BookOutcome
from ayvu.jobs import JobRequest
from ayvu.projects.schema import open_job_repository
from ayvu.interfaces.cli.app import app
from ayvu.interfaces.cli.run_messages import _print_project_open_failure, _print_translation_failure
from ayvu.kernel import UserMode
from tests.support.cli_rich_runtime_support import (
    Transport, config, invoke, isolate, runner, text,  # noqa: F401
)
from tests.support.cli_translate_project_support import _book
from tests.support.sqlite_corruption import corrupt_table, safe_sqlite_paths  # noqa: F401

TABLES = ('provider_usage', 'provenance_records', 'job_artifacts', 'translation_jobs', 'remote_egress_consents')


def assert_corruption(result, transport, output, *, already_sent=False):
    written = text(result)
    assert result.exit_code == 1, written
    assert 'banco de dados do projeto está danificado' in written
    assert 'Nada foi publicado' in written
    assert 'Preserve a pasta' in written
    assert 'cache-and-resume.md#damaged-project-database' in written
    assert 'permissões' not in written and 'not_recoverable' not in written
    assert 'use ayvu resume' not in written
    if not already_sent:
        assert not transport.requests
    assert not output.exists()


@pytest.mark.parametrize('table', TABLES)
@pytest.mark.parametrize('cached', [False, True], ids=['empty-cache', 'full-cache'])
def test_translate_refuses_damaged_project_before_requests(tmp_path, monkeypatch, safe_sqlite_paths, table, cached):
    config(tmp_path)
    source = _book(tmp_path / 'book.epub')
    healthy, _ = invoke(tmp_path, monkeypatch, source)
    assert healthy.exit_code == 0, text(healthy)
    database, = (tmp_path / 'processing' / 'projects').glob('*/project.sqlite')
    corrupt_table(database, table)
    before = database.read_bytes()
    output = tmp_path / 'refused.epub'
    arguments = () if cached else ('--cache', str(tmp_path / 'empty.sqlite'))
    result, transport = invoke(tmp_path, monkeypatch, source, *arguments, output=output)
    assert_corruption(result, transport, output)
    assert database.read_bytes() == before
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute('PRAGMA integrity_check(1)').fetchone() != ('ok',)
    # Repeating a refused run must not make progress through the book.
    again, transport = invoke(tmp_path, monkeypatch, source, *arguments, output=output)
    assert_corruption(again, transport, output)


@pytest.mark.parametrize('table', TABLES)
def test_resume_reports_project_corruption(tmp_path, monkeypatch, safe_sqlite_paths, table):
    config(tmp_path)
    source = _book(tmp_path / 'book.epub')

    def interrupt(_):
        raise KeyboardInterrupt

    stopped, _ = invoke(tmp_path, monkeypatch, source, session=Transport(on_post=interrupt))
    assert stopped.exit_code == 1
    database, = (tmp_path / 'processing' / 'projects').glob('*/project.sqlite')
    corrupt_table(database, table)
    before = database.read_bytes()
    transport = Transport()
    monkeypatch.setattr('ayvu.providers.libretranslate.client.requests.Session', lambda: transport)
    result = runner.invoke(app,
                           ['--mode', 'developer', 'resume', str(source)])
    assert_corruption(result, transport, tmp_path / 'out.epub')
    assert database.read_bytes() == before


@pytest.mark.parametrize('before_job', [False, True])
def test_corruption_has_recovery_guidance_before_or_after_job_creation(before_job, tmp_path, capsys):
    if before_job:
        _print_project_open_failure('integrity_failed', UserMode.COMMON)
    else:
        _print_translation_failure(_BookOutcome(failure='integrity_failed'), tmp_path / 'out.epub', UserMode.COMMON)
    written = capsys.readouterr().out
    assert 'banco de dados do projeto está danificado' in written
    assert 'Nada foi publicado' in written and 'Preserve a pasta' in written
    assert 'cache-and-resume.md#damaged-project-database' in written
    assert 'permissões' not in written


@pytest.mark.parametrize('table', TABLES[:4])
def test_damage_after_first_provider_result_stops_further_chapters(tmp_path, monkeypatch, safe_sqlite_paths, table):
    config(tmp_path)
    source = _book(tmp_path / 'book.epub')
    damaged = False

    def damage(_):
        nonlocal damaged
        if not damaged:
            database, = (tmp_path / 'processing' / 'projects').glob('*/project.sqlite')
            corrupt_table(database, table)
            damaged = True

    result, transport = invoke(tmp_path, monkeypatch, source, session=Transport(on_post=damage))
    assert damaged
    assert transport.posts  # the damage came after a provider request; the second chapter was never sent
    assert 'Goodbye reader.' not in transport.posts
    assert_corruption(result, transport, tmp_path / 'out.epub', already_sent=True)
    again, transport = invoke(tmp_path, monkeypatch, source)
    assert_corruption(again, transport, tmp_path / 'out.epub')


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob('*') if path.is_file()}


def test_corrupt_current_project_exits_project_unavailable_without_writes(
        tmp_path, monkeypatch, isolate, safe_sqlite_paths):
    config(tmp_path)
    source = _book(tmp_path / 'synthetic.epub')
    healthy, _ = invoke(tmp_path, monkeypatch, source, '--overwrite')
    assert healthy.exit_code == 0, healthy.output
    database = next((tmp_path / 'processing' / 'projects').glob('*/project.sqlite'))
    project_id = database.parent.name
    jobs = open_job_repository(database, database.parent / 'backups' / 'schema', project_id)
    # Force the initial state-filtered read to visit a job page before any insertion.
    jobs.create(JobRequest(project_id, 'translate_project', 2, 'sha256:' + 'a' * 64))
    corrupt_table(database, 'translation_jobs')
    before = snapshot(tmp_path)
    statements = []
    original = sqlite3.connect

    def traced(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite3, 'connect', traced)
    result, session = invoke(tmp_path, monkeypatch, source, '--overwrite')
    assert result.exit_code == 1
    # This is the CLI's project_unavailable branch, with the typed storage detail.
    output = ' '.join(result.output.split())
    assert 'O banco de dados do projeto está danificado.' in output
    assert 'integrity_failed' in output
    assert 'Nada foi publicado nesta execução.' in output
    assert not session.requests
    assert not any('integrity_check' in sql.lower() for sql in statements)
    assert statements.count('PRAGMA quick_check(1)') == 1
    assert not any(sql.startswith('INSERT INTO translation_jobs') for sql in statements)
    assert snapshot(tmp_path) == before


def test_corruption_found_after_publication_preserves_the_publication_notice(tmp_path, capsys):
    from ayvu.translation import EngineResult, TranslateProjectResult

    result = TranslateProjectResult('project', engine=EngineResult(output_written=True))
    _print_translation_failure(_BookOutcome(failure='integrity_failed', job_result=result),
                               tmp_path / 'out.epub', UserMode.COMMON)
    written = capsys.readouterr().out
    assert 'banco de dados do projeto está danificado' in written
    assert 'já foi publicado' in written and 'out.epub' in written
    assert 'Nada foi publicado' not in written
    assert 'Preserve a pasta' in written
