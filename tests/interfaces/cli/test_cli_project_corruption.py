"""A corrupt current project is refused before a new job or provider request."""
import sqlite3

from ayvu.jobs import JobRequest
from ayvu.projects.schema import open_job_repository

from tests.support.cli_rich_runtime_support import config, invoke, isolate  # noqa: F401
from tests.support.cli_translate_project_support import _book
from tests.support.sqlite_corruption import corrupt_table, safe_sqlite_paths  # noqa: F401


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
    assert 'Não foi possível abrir o estado do projeto local.' in output
    assert 'integrity_failed' in output
    assert 'Nada foi traduzido nem escrito.' in output
    assert not session.requests
    assert not any('integrity_check' in sql.lower() for sql in statements)
    assert any('FROM translation_jobs' in sql for sql in statements)
    assert not any(sql.startswith('INSERT INTO translation_jobs') for sql in statements)
    assert snapshot(tmp_path) == before
