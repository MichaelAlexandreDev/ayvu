"""Project-open diagnostics exercise the real CLI and composition boundary."""
from contextlib import closing
import sqlite3

import pytest

from ayvu.composition.builders import translate_project as composition
from ayvu.kernel import JobError
from ayvu.projects.schema import project_migration_runner
from tests.support.cli_rich_runtime_support import labeled_runtime
from tests.support.cli_translate_project_support import _isolated_from_the_user, _run


MESSAGES = {
    "busy": (
        "Outro comando do Ayvu está usando este projeto.",
        "Espere o outro comando terminar e repita. Nada foi traduzido nem escrito.",
    ),
    "deadline": (
        "O disco demorou demais para abrir o projeto local.",
        "Repita o comando. Se continuar, a pasta de processamento pode estar em um armazenamento lento. "
        "Nada foi traduzido nem escrito.",
    ),
    "permission": (
        "Não foi possível abrir o estado do projeto local.",
        "Verifique as permissões da pasta de processamento e repita. Nada foi traduzido nem escrito.",
    ),
}


@pytest.mark.parametrize("code", MESSAGES)
def test_project_opener_failure_keeps_the_code_and_gives_the_next_step(tmp_path, monkeypatch, code):
    def fail(*_args, **_kwargs):
        raise JobError(code)

    monkeypatch.setattr(composition, "open_job_repository", fail)
    monkeypatch.setattr("ayvu.interfaces.cli.render.console.width", 240)
    invocation, session = _run(tmp_path, monkeypatch)
    summary, next_step = MESSAGES[code]
    assert invocation.exit_code == 1, invocation.output
    assert f"{summary}\nDetalhe técnico: {code}\n{next_step}\n" in invocation.output
    assert not session.posts
    assert not (tmp_path / "out.epub").exists()


def test_real_project_database_lock_reaches_the_busy_message(tmp_path, monkeypatch):
    probe = project_migration_runner().migrate(tmp_path / "probe.sqlite", tmp_path / "backups")
    if probe.error == "unsafe_path":
        pytest.skip("SQLite runner refuses sandbox-owned path ancestors (unsafe_path)")
    assert probe.ok, probe.error
    real_open = composition.open_job_repository
    observed = []

    def locked_open(database, backups, project_id, **kwargs):
        runner = project_migration_runner()
        # A prior project schema requires a write transaction on the next open.
        seeded = runner.migrate(database, backups, target_version=6)
        assert seeded.ok, seeded.error
        with closing(sqlite3.connect(database, isolation_level=None)) as holder:
            holder.execute("BEGIN IMMEDIATE")
            try:
                result = runner.migrate(database, backups)
                observed.append(result.error)
                assert result.error == "busy"
                return real_open(database, backups, project_id, **kwargs)
            finally:
                holder.execute("ROLLBACK")

    monkeypatch.setattr(composition, "open_job_repository", locked_open)
    invocation, session = _run(tmp_path, monkeypatch)
    assert observed == ["busy"], (invocation.output, invocation.exception)
    assert invocation.exit_code == 1, invocation.output
    assert MESSAGES["busy"][0] in invocation.output
    assert "Detalhe técnico: busy" in invocation.output
    assert not session.posts
    assert not (tmp_path / "out.epub").exists()
