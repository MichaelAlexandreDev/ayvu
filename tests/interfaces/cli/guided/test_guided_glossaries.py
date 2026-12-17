import json
from ayvu.interfaces.cli.app import app
from tests.support.cli_support import isolated_config, runner


def test_root_command_creates_guided_glossary(isolated_config, tmp_path, monkeypatch):
    monkeypatch.setattr("ayvu.interfaces.cli.settings.default_processing_dir", lambda: tmp_path / "missing")

    result = runner.invoke(
        app,
        [],
        input="5\n1\nTechnical Terms\nGame Loop\n1\nloop de jogo\ny\nObserver\n2\nn\ny\n",
    )

    glossary_path = isolated_config.parent / "glossaries" / "technical-terms.json"
    assert result.exit_code == 0
    assert "Glossaries" in result.output
    assert "Glossary preview" in result.output
    assert "Glossary saved:" in result.output
    assert json.loads(glossary_path.read_text(encoding="utf-8")) == {
        "Game Loop": {"rule": "translate", "translation": "loop de jogo"},
        "Observer": {"rule": "preserve"},
    }


def test_root_command_edits_guided_glossary(isolated_config, tmp_path, monkeypatch):
    monkeypatch.setattr("ayvu.interfaces.cli.settings.default_processing_dir", lambda: tmp_path / "missing")
    glossary_dir = isolated_config.parent / "glossaries"
    glossary_dir.mkdir()
    glossary_path = glossary_dir / "technical.json"
    glossary_path.write_text('{"Observer": {"rule": "preserve"}}\n', encoding="utf-8")

    result = runner.invoke(
        app,
        [],
        input="5\n2\n1\nObject Pool\n1\npool de objetos\nn\ny\n",
    )

    assert result.exit_code == 0
    assert "Edit saved glossary" in result.output
    assert "Saved glossaries" in result.output
    assert "Term added:" in result.output
    assert json.loads(glossary_path.read_text(encoding="utf-8")) == {
        "Observer": {"rule": "preserve"},
        "Object Pool": {"rule": "translate", "translation": "pool de objetos"},
    }


def test_case_duplicate_diagnostic_reaches_the_cli(isolated_config):
    directory = isolated_config.parent / "glossaries"
    directory.mkdir()
    path = directory / "synthetic.json"
    path.write_text('{"Rome": "Roma", "rome": "cidade"}')
    before = path.read_bytes()
    result = runner.invoke(app, [], input="5\n3\n1\n")
    assert result.exit_code == 0
    assert "terms that differ only by case" in result.output
    assert "Remove or merge them, or mark every one of them case_sensitive." in result.output
    assert "Rome" not in result.output and "cidade" not in result.output
    assert path.read_bytes() == before


def test_editing_other_terms_keeps_existing_sensitivity(isolated_config):
    directory = isolated_config.parent / "glossaries"
    directory.mkdir()
    path = directory / "synthetic.json"
    path.write_text('{"US": {"rule": "translate", "translation": "EUA", "case_sensitive": true}}')
    result = runner.invoke(app, [], input="5\n2\n1\ncat\n1\ndog\nn\ny\n")
    assert result.exit_code == 0
    assert json.loads(path.read_text())["US"]["case_sensitive"] is True
