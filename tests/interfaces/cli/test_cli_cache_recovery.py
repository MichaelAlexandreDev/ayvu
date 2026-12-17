"""A crash-left journal in the v2 cache recovers on the next run, and damage is named as damage (#445)."""
from tests.support.cli_rich_runtime_support import config, invoke, isolate, text  # noqa: F401
from tests.support.cli_translate_project_support import _book
from tests.support.sqlite_corruption import corrupt_table, safe_sqlite_paths  # noqa: F401
from tests.support.sqlite_hot_journal import leave_hot_journal


def _posts(session):
    return [request for request in session.requests if request[0] == "POST"]


def test_a_hot_journal_is_rolled_back_and_the_cache_is_reused(tmp_path, monkeypatch, isolate, safe_sqlite_paths):
    config(tmp_path)
    source = _book(tmp_path / "book.epub")
    first, _ = invoke(tmp_path, monkeypatch, source)
    assert first.exit_code == 0, text(first)
    cache = tmp_path / "cache.sqlite.v2.sqlite"
    leave_hot_journal(cache)
    again, session = invoke(tmp_path, monkeypatch, source, "--overwrite")
    assert again.exit_code == 0, text(again)
    assert _posts(session) == []  # every segment came from the recovered cache
    assert not cache.with_name(cache.name + "-journal").exists()


def test_a_damaged_cache_is_reported_as_damaged(tmp_path, monkeypatch, isolate, safe_sqlite_paths):
    config(tmp_path)
    source = _book(tmp_path / "book.epub")
    first, _ = invoke(tmp_path, monkeypatch, source)
    assert first.exit_code == 0, text(first)
    corrupt_table(tmp_path / "cache.sqlite.v2.sqlite", "cache_entries_v2")
    again, session = invoke(tmp_path, monkeypatch, source, "--overwrite")
    output = " ".join(text(again).split())
    assert again.exit_code == 1 and _posts(session) == []
    assert "O cache de traduções (arquivo irmão de --cache) está danificado." in output
    assert "cache_corrupt" in output and "permissões" not in output
