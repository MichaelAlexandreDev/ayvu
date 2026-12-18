"""Root option placement is checked before provider construction."""
import re

import pytest
from typer.testing import CliRunner

from ayvu.interfaces.cli.app import app
from ayvu.composition.builders import providers, rich_provider, translate_transient, llm


def plain(text):
    """The CLI colours its errors and help under GitHub Actions, which splits option names with escape codes."""
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text).split())


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(tmp_path))
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'book.epub').write_bytes(b'placeholder')
    def forbidden(*args, **kwargs):
        pytest.fail('provider constructed')
    monkeypatch.setattr(providers, 'LibreTranslateTranslator', forbidden)
    monkeypatch.setattr(providers, 'ollama_provider_session', forbidden)
    monkeypatch.setattr(rich_provider, 'LibreTranslateProvider', forbidden)
    monkeypatch.setattr(translate_transient, 'LibreTranslateProvider', forbidden)
    monkeypatch.setattr(llm, 'LlmTranslationProvider', forbidden)


@pytest.mark.parametrize('flags,option', [
    (['--translator', 'ollama', '--model', 'qwen'], '--translator'),
    (['--model', 'qwen'], '--model'),
    (['--url', 'http://localhost:9999'], '--url'),
    (['--preview', 'book.epub'], '--preview'),
])
def test_preview_options_before_translate_are_refused(flags, option):
    result = CliRunner().invoke(app, [*flags, 'translate', 'book.epub', '--dry-run'])
    assert result.exit_code == 2
    assert option in plain(result.output) and ('depois' in plain(result.output) or 'não aceita' in plain(result.output))


@pytest.mark.parametrize('command', ['translate', 'resume'])
@pytest.mark.parametrize('option,value', [('--max-cost', '1'), ('--no-batch', None),
                                          ('--style', 'fluente'), ('--style-note', 'note')])
def test_root_options_after_translation_command_have_hint(command, option, value):
    args = [command] + (['book.epub'] if command == 'translate' else []) + [option]
    if value is not None:
        args.append(value)
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 2
    assert 'No such option' in plain(result.output) and option in plain(result.output)
    assert 'antes' in plain(result.output) and command in plain(result.output)


def test_cost_before_inspect_warns_and_preserves_result(monkeypatch):
    from ayvu.interfaces.cli.commands import content
    class Fake:
        def inspect_path(self, path):
            from types import SimpleNamespace
            return SimpleNamespace(failure=None, title='Book', authors=[], language='en', document_count=1, item_count=1)
    monkeypatch.setattr(content, 'open_content_use_cases', lambda: Fake())
    runner = CliRunner()
    baseline = runner.invoke(app, ['inspect', 'book.epub'])
    result = runner.invoke(app, ['--max-cost', '1', 'inspect', 'book.epub'])
    assert result.exit_code == baseline.exit_code == 0
    assert result.stdout == baseline.stdout
    assert '--max-cost' in plain(result.stderr) and 'sem efeito' in plain(result.stderr)


@pytest.mark.parametrize('command', ['translate', 'resume'])
def test_help_explains_root_options(command):
    result = CliRunner().invoke(app, [command, '--help'])
    assert result.exit_code == 0
    for option in ('--max-cost', '--no-batch', '--style', '--style-note'):
        assert option in plain(result.stdout)
    assert 'before' in plain(result.stdout)


@pytest.mark.parametrize('command', ['inspect', 'extract'])
@pytest.mark.parametrize('flags', [['--max-cost', '1'], ['--no-batch'],
                                   ['--style', 'fluente'], ['--style-note', 'x']])
def test_unused_translation_options_warn_for_non_translation(monkeypatch, command, flags):
    from ayvu.interfaces.cli.commands import content
    from types import SimpleNamespace
    class Fake:
        def inspect_path(self, path):
            return SimpleNamespace(failure=None, title='Book', authors=[], language='en', document_count=1, item_count=1)
        def export_path(self, path, output, overwrite=False):
            return SimpleNamespace(failure=None, completed_count=1)
    monkeypatch.setattr(content, 'open_content_use_cases', lambda: Fake())
    args = [command, 'book.epub'] + (['--output', 'out'] if command == 'extract' else [])
    runner = CliRunner()
    baseline = runner.invoke(app, args)
    result = runner.invoke(app, flags + args)
    assert result.exit_code == baseline.exit_code == 0
    assert result.stdout == baseline.stdout
    assert flags[0] in plain(result.stderr) and 'sem efeito' in plain(result.stderr)


def test_preview_option_on_resume_is_refused_without_echoing_value():
    result = CliRunner().invoke(app, ['--url', 'http://private:secret@localhost', 'resume'])
    assert result.exit_code == 2
    assert '--url' in plain(result.output) and 'resume não aceita' in plain(result.output)
    assert 'secret' not in plain(result.output)


def test_mode_hint_keeps_similar_option_suggestion():
    result = CliRunner().invoke(app, ['translate', 'book.epub', '--mode', 'developer'])
    assert result.exit_code == 2
    assert 'antes' in plain(result.output) and '--mode' in plain(result.output)
    assert 'Possible options: --model' in plain(result.output)
