"""A real SQLite lock on the approved-memory database reaches the CLI."""
from contextlib import closing
import sqlite3

from ayvu.composition.builders import rich_workers
from ayvu.knowledge.memory.approved.store import memory_migration_runner
from tests.support.cli_rich_runtime_support import config, invoke, isolate, text  # noqa: F401
from tests.support.epub_fakes import epub_bytes
from tests.support.sqlite_corruption import safe_sqlite_paths  # noqa: F401


def test_held_memory_database_stops_cli_before_translation(tmp_path, monkeypatch, safe_sqlite_paths):
    config(tmp_path)
    source = tmp_path / 'synthetic.epub'
    source.write_bytes(epub_bytes())
    original = source.read_bytes()
    real_open = rich_workers.open_approved_memory
    observed = []

    def locked_open(directory, **kwargs):
        database = directory / 'approved-memory.sqlite'
        backups = directory / 'backups' / 'approved-memory-schema'
        runner = memory_migration_runner()
        seeded = runner.migrate(database, backups, target_version=1)
        assert seeded.ok, seeded.error
        with closing(sqlite3.connect(database, isolation_level=None)) as holder:
            holder.execute('BEGIN EXCLUSIVE')
            try:
                probe = runner.migrate(database, backups)
                observed.append(probe.error)
                assert probe.error == 'busy'
                return real_open(directory, **kwargs)
            finally:
                holder.execute('ROLLBACK')

    monkeypatch.setattr(rich_workers, 'open_approved_memory', locked_open)
    result, transport = invoke(tmp_path, monkeypatch, source, '--translation-memory')
    output = ' '.join(text(result).split())
    assert observed == ['busy'], output
    assert result.exit_code == 1
    assert 'Outro comando do Ayvu está usando este projeto.' in output
    assert 'Espere o outro comando terminar e repita.' in output
    assert 'Detalhe técnico: busy' in output
    assert str(tmp_path) not in output
    assert not transport.posts
    assert not (tmp_path / 'out.epub').exists()
    assert source.read_bytes() == original


def test_other_memory_failure_keeps_the_existing_message(tmp_path, capsys):
    from ayvu.composition.cli import _BookOutcome
    from ayvu.interfaces.cli.run_messages import _print_translation_failure
    from ayvu.kernel import UserMode
    from ayvu.knowledge.memory.approved import MemoryStorageError

    outcome = _BookOutcome(failure='rich_translation_failed', raised=MemoryStorageError('io'))
    _print_translation_failure(outcome, tmp_path / 'out.epub', UserMode.DEVELOPER)
    output = ' '.join(capsys.readouterr().out.split())
    assert 'A tradução rich/v2 parou; nenhum EPUB parcial foi publicado.' in output
    assert 'Detalhe técnico: io' in output
    assert 'use ayvu resume após corrigir a falha.' in output
