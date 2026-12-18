"""CLI guidance follows the selected provider and validates guided language input (#459)."""
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from ayvu.interfaces.cli.app import app
from ayvu.interfaces.cli.guided import language, preferences
from ayvu.preferences import MODEL_TRANSLATORS, AyvuConfig
from ayvu.providers import DiscoveredLanguage
from tests.support.cli_rich_runtime_support import text
from tests.support.epub_fakes import epub_bytes


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "book.epub").write_bytes(epub_bytes())


def invoke(*args, input=None):
    return CliRunner().invoke(app, list(args), input=input)


def flat(result):
    return " ".join(text(result).split())


@pytest.mark.parametrize("provider", ["ollama", "anthropic", "openai"])
@pytest.mark.parametrize("has_model", [False, True])
@pytest.mark.parametrize("mode", ["dry-run", "cache-only", "preview"])
def test_model_and_modes(provider, has_model, mode):
    model = ["--model", "model-test"] if has_model else []
    if mode == "preview":
        args = ["--mode", "developer", "--preview", "book.epub", "--translator", provider, *model]
    else:
        args = ["--mode", "developer", "translate", "book.epub", "--translator", provider, *model, f"--{mode}"]
    result = invoke(*args)
    out = flat(result)
    if mode != "dry-run":
        assert result.exit_code == 1 and "Previews and cache-only runs are not available" in out
    elif not has_model:
        assert result.exit_code == 1 and "needs" in out and "model" in out and "Previews" not in out
    else:
        assert result.exit_code == 0, out
        assert "Translation report" in out


def test_registry_names_in_help_and_unknown_error():
    for args in [("--help",), ("translate", "--help"), ("resume", "--help"),
                 ("languages", "--help"), ("test-translator", "--help"),
                 ("--mode", "developer", "translate", "book.epub", "--translator", "unknown")]:
        output = flat(invoke(*args))
        assert all(name in output for name in MODEL_TRANSLATORS), output


@pytest.mark.parametrize("answers, expected, warning", [("9\n2\n", "pt", False),
    ("?\nen\n", "en", False), ("abc\n", "abc", True), ("en\n", "en", False)])
def test_guided_language_reprompts_or_warns(monkeypatch, capsys, answers, expected, warning):
    languages = (DiscoveredLanguage("en", "English"), DiscoveredLanguage("pt", "Portuguese"))
    monkeypatch.setattr(language, "_load_languages_for_guided_selection", lambda **_: languages)
    values = iter(answers.splitlines())
    monkeypatch.setattr(language.typer, "prompt", lambda *a, **k: next(values))
    assert language._prompt_target_language_code("pt") == expected
    output = capsys.readouterr().out
    assert ("not listed" in output) == warning
    if answers.startswith(("9", "?")):
        assert "Invalid language option or code" in output


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
@pytest.mark.parametrize("mode", ["common", "developer"])
def test_remote_loopback_guidance(provider, mode):
    result = invoke("--mode", mode, "translate", "book.epub", "--translator", provider, "--model", "model-test", input="y\n")
    output = flat(result)
    assert result.exit_code == 1
    if mode == "developer":
        assert "motivo=unsupported_scheme" in output
    assert "--network-policy remote" in output and "--consent-remote" in output
    assert "Use --network-policy loopback" not in output and "A remote provider" not in output


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
def test_remote_policy_with_a_plain_http_url_names_the_url_not_the_policy(provider):
    output = flat(invoke("--mode", "developer", "translate", "book.epub", "--translator", provider, "--model", "model-test",
                         "--network-policy", "remote", "--url", "http://example.test"))
    assert "motivo=unsupported_scheme" in output and "corrija --url" in output
    assert "precisa de --network-policy remote" not in output and "--network-policy loopback" not in output


def test_libretranslate_https_keeps_local_policy_guidance():
    result = invoke("--mode", "developer", "--preview", "book.epub", "--model", "local-model", "--url", "https://example.test")
    output = flat(result)
    assert result.exit_code == 1 and "motivo=unsupported_scheme" in output
    assert "Use --network-policy loopback" in output


def test_closed_guided_input_aborts_without_retry(monkeypatch):
    monkeypatch.setattr(language, "_load_languages_for_guided_selection", lambda **_: ())
    calls = []
    def closed(*args, **kwargs):
        calls.append(True)
        raise typer.Abort()
    monkeypatch.setattr(language.typer, "prompt", closed)
    with pytest.raises(typer.Abort):
        language._prompt_target_language_code("pt")
    assert len(calls) == 1


def test_guide_lists_registry_names():
    guide = (Path(__file__).resolve().parents[3] / "docs/guide/translating.md").read_text()
    assert all(name in guide for name in MODEL_TRANSLATORS)


def test_guided_unknown_translator_lists_registry(capsys):
    config = AyvuConfig.default()
    assert preferences._settings_with_translator_model(config, "unknown") == config
    output = capsys.readouterr().out
    assert "Unknown translator" in output
    assert all(name in output for name in MODEL_TRANSLATORS)
