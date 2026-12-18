import sqlite3

import pytest

from ayvu.interfaces.cli.app import app
from ayvu.kernel import LanguagePair
from ayvu.translation.preflight import check_book_resources
from tests.support.cli_support import runner
from tests.support.epub_fakes import epub_bytes


@pytest.mark.parametrize(('data', 'code'), [
    (b'', 'corrupt_archive'),
    (b'not a zip', 'corrupt_archive'),
    (epub_bytes(drop=('META-INF/container.xml',)), 'missing_container'),
    (epub_bytes(replace={'META-INF/container.xml': b'<broken'}), 'malformed_container'),
])
def test_corrupt_book_detail_matches_inspect(tmp_path, monkeypatch, data, code):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'config'))
    monkeypatch.chdir(tmp_path)
    book = tmp_path / 'private.epub'
    book.write_bytes(data)
    inspect = runner.invoke(app, ['inspect', str(book)])
    translate = runner.invoke(app, ['translate', str(book), '--source', 'en', '--target', 'pt',
                                    '--model', 'synthetic', '--dry-run'])
    for result in (inspect, translate):
        assert result.exit_code == 1
        assert f'Detalhe técnico: {code}' in result.output
        assert str(tmp_path) not in result.output
        assert 'Bad Zip file' not in result.output
    assert book.read_bytes() == data


@pytest.mark.parametrize('failure', ['os', 'sqlite'])
def test_cache_failure_detail_is_private_in_cli(tmp_path, monkeypatch, failure):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path / 'config'))
    monkeypatch.chdir(tmp_path)
    book = tmp_path / 'book.epub'
    book.write_bytes(epub_bytes())
    cache = tmp_path / 'private-cache'
    cache.write_text('not a directory')

    def fail_cache(path):
        if failure == 'sqlite':
            sqlite3.connect(path / 'cache.sqlite')
        else:
            raise OSError(f'{path}: private failure Bad Zip file')

    def preflight(**_kwargs):
        return check_book_resources(epub_path=book, cache_path=cache, glossary_path=None,
                                    language_pair=LanguagePair('en', 'pt'), cache_check=fail_cache)

    monkeypatch.setattr('ayvu.composition.cli._local_preflight', preflight)
    result = runner.invoke(app, ['translate', str(book), '--source', 'en', '--target', 'pt',
                                 '--model', 'synthetic', '--dry-run'])
    assert result.exit_code == 1
    assert 'Detalhe técnico: cache_not_writable' in result.output
    assert str(tmp_path) not in result.output
    assert 'private failure' not in result.output and 'Bad Zip file' not in result.output
