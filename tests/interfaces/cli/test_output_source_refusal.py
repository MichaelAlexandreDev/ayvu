"""Source aliases are refused while planning, before provider or state work."""
import hashlib
import os

import pytest
from typer.testing import CliRunner

from ayvu.interfaces.cli.app import app
from tests.support.cli_rich_runtime_support import Transport, config
from tests.support.cli_translate_project_support import _args
from tests.support.epub_fakes import epub_bytes


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("ayvu.interfaces.cli.settings._processing_dir", lambda _: tmp_path / "processing")
    config(tmp_path)


def check(result, source, digest, transport, root):
    assert result.exit_code == 1, result.output
    assert "saída é o próprio EPUB original" in " ".join(result.output.split())
    assert "Escolha outra saída" in result.output
    assert "--overwrite" not in result.output
    assert str(root) not in result.output
    assert not transport.requests
    assert not (root / "processing").exists()
    assert not (root / "cache.sqlite").exists()
    assert hashlib.sha256(source.read_bytes()).digest() == digest


@pytest.mark.parametrize("flags", [(), ("--overwrite",), ("--cache-only", "--overwrite")])
@pytest.mark.parametrize("alias", ["same", "hard", "symlink"])
def test_translate_refuses_source_before_work(tmp_path, monkeypatch, flags, alias):
    source = tmp_path / "book.epub"
    source.write_bytes(epub_bytes())
    dest = tmp_path / "alias.epub" if alias != "same" else source
    if alias == "hard":
        os.link(source, dest)
    elif alias == "symlink":
        dest.symlink_to(source)
    digest = hashlib.sha256(source.read_bytes()).digest()
    transport = Transport()
    monkeypatch.setattr("ayvu.providers.libretranslate.client.requests.Session", lambda: transport)
    result = CliRunner().invoke(app, _args(tmp_path, source, *flags, output=dest))
    check(result, source, digest, transport, tmp_path)


def test_preview_refuses_source_alias_before_work(tmp_path, monkeypatch):
    source = tmp_path / "book.epub"
    source.write_bytes(epub_bytes())
    digest = hashlib.sha256(source.read_bytes()).digest()
    preview_dir = tmp_path / "preview"
    preview_dir.mkdir()
    (preview_dir / "book-preview.epub").symlink_to(source)
    monkeypatch.setattr("ayvu.interfaces.cli.output._preview_books_dir", lambda _: preview_dir)
    transport = Transport()
    monkeypatch.setattr("ayvu.providers.libretranslate.client.requests.Session", lambda: transport)
    result = CliRunner().invoke(app, ["--mode", "developer", "--preview", str(source)])
    assert result.exit_code == 1 and "saída é o próprio EPUB original" in " ".join(result.output.split())
    assert not transport.requests and not (tmp_path / "processing").exists()
    assert hashlib.sha256(source.read_bytes()).digest() == digest


def test_batch_refuses_source_alias_before_work(tmp_path, monkeypatch):
    source = tmp_path / "book.epub"
    source.write_bytes(epub_bytes())
    other = tmp_path / "other.epub"
    other.write_bytes(epub_bytes())
    output = tmp_path / "out"
    output.mkdir()
    (output / "book-pt.epub").symlink_to(source)
    digest = hashlib.sha256(source.read_bytes()).digest()
    transport = Transport()
    monkeypatch.setattr("ayvu.providers.libretranslate.client.requests.Session", lambda: transport)
    result = CliRunner().invoke(app, ["--mode", "developer", "translate", str(source), str(other),
                                    "--source", "en", "--target", "pt", "--output-dir", str(output), "--overwrite"])
    assert result.exit_code == 1 and "saída é o próprio EPUB original" in " ".join(result.output.split())
    assert not transport.requests and not (tmp_path / "processing").exists()
    assert hashlib.sha256(source.read_bytes()).digest() == digest


def test_unknown_alias_is_refused_before_work(tmp_path, monkeypatch):
    source = tmp_path / "book.epub"
    source.write_bytes(epub_bytes())
    digest = hashlib.sha256(source.read_bytes()).digest()
    destination = tmp_path / "dangling.epub"
    destination.symlink_to(tmp_path / "missing.epub")
    transport = Transport()
    monkeypatch.setattr("ayvu.providers.libretranslate.client.requests.Session", lambda: transport)
    result = CliRunner().invoke(app, _args(tmp_path, source, "--overwrite", output=destination))
    assert result.exit_code == 1 and "output_alias_unknown" in result.output
    assert not transport.requests and not (tmp_path / "processing").exists()
    assert hashlib.sha256(source.read_bytes()).digest() == digest


def test_publication_guard_still_refuses_when_cli_check_is_bypassed(tmp_path):
    from ayvu.composition.builders.transient_publication import LocalTransientPublication
    from ayvu.formats.local import LocalFormatSource
    from ayvu.translation import TranslationExecutionError

    source = tmp_path / "book.epub"
    source.write_bytes(epub_bytes())
    digest = hashlib.sha256(source.read_bytes()).digest()
    with pytest.raises(TranslationExecutionError) as failure:
        LocalTransientPublication(source, overwrite=True)._check(LocalFormatSource(source), None)
    assert failure.value.failure.code == "output_is_source"
    assert hashlib.sha256(source.read_bytes()).digest() == digest
