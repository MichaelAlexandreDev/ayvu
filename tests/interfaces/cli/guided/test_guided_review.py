"""The guided "Revisão" menu (#385): review with AI, decide on suggestions one by one or in bulk, publish."""
from __future__ import annotations

import json

from ayvu.interfaces.cli.app import app
from ayvu.review import decode_review_package
from tests.support.ai_acceptance_support import ai_reviewed, unit_outcomes
from tests.support.ai_review_fakes import reviewing_ollama  # noqa: F401
from tests.support.cli_rich_runtime_support import labeled_runtime, text  # noqa: F401
from tests.support.cli_translate_project_support import _isolated_from_the_user, runner  # noqa: F401


def _rows(path):
    return {" ".join(row.source_text.split()[:2]): row for row in decode_review_package(path.read_bytes()).rows}


def _menu(tmp_path, monkeypatch, input_text):
    monkeypatch.setattr("ayvu.interfaces.cli.settings.default_processing_dir", lambda: tmp_path / "processing")
    return runner.invoke(app, [], input=input_text)


def test_the_menu_offers_a_review_entry(tmp_path, monkeypatch):
    result = _menu(tmp_path, monkeypatch, "7\n0\n0\n")
    output = text(result)
    assert result.exit_code == 0, output
    assert "Revisão" in output and "Revisar com IA" in output and "Gerar o EPUB revisado" in output


def test_one_by_one_accepts_a_suggestion_and_saves_it_in_the_package(tmp_path, monkeypatch, reviewing_ollama):
    _, package = ai_reviewed(tmp_path, reviewing_ollama)

    result = _menu(tmp_path, monkeypatch, f"7\n2\n{package}\n1\na\n0\n")

    assert result.exit_code == 0, text(result)
    output = " ".join(text(result).split())
    assert "Sugestão 1 de 1" in output and "mistranslation" in output and "REVISTO:Hello reader." in output
    assert _rows(package)["Hello reader."].review_status == "reviewed"
    assert _rows(package)["Hello reader."].reviewed_text == _rows(package)["Hello reader."].ai_suggestion


def test_rejecting_keeps_the_machine_translation_and_skipping_and_quitting_decide_nothing(tmp_path, monkeypatch,
                                                                                         reviewing_ollama):
    _, package = ai_reviewed(tmp_path, reviewing_ollama)
    before = package.read_bytes()
    for choice in ("p", "s"):
        assert _menu(tmp_path, monkeypatch, f"7\n2\n{package}\n1\n{choice}\n0\n").exit_code == 0
        assert package.read_bytes() == before
    result = _menu(tmp_path, monkeypatch, f"7\n2\n{package}\n1\nr\n0\n")
    assert result.exit_code == 0, text(result)
    row = _rows(package)["Hello reader."]
    assert (row.review_status, row.reviewed_text) == ("reviewed", row.machine_translation)


def test_an_edit_that_breaks_a_placeholder_is_refused_at_once_and_a_good_one_is_saved(tmp_path, monkeypatch,
                                                                                    reviewing_ollama):
    _, package = ai_reviewed(tmp_path, reviewing_ollama)

    result = _menu(tmp_path, monkeypatch, f"7\n2\n{package}\n1\ne\nOlá __AYVU_TAG_0__ leitor\ne\nOlá, leitor.\n0\n")

    assert result.exit_code == 0, text(result)
    output = " ".join(text(result).split())
    assert "Nada foi salvo" in output and "não tem" in output
    assert _rows(package)["Hello reader."].reviewed_text == "Olá, leitor."


def test_bulk_asks_for_a_confirmed_count_and_declining_changes_nothing(tmp_path, monkeypatch, reviewing_ollama):
    _, package = ai_reviewed(tmp_path, reviewing_ollama)
    before = package.read_bytes()

    declined = _menu(tmp_path, monkeypatch, f"7\n2\n{package}\n2\nmistranslation\nmajor\nn\n0\n")
    assert declined.exit_code == 0 and "Aceitar 1 sugestão" in " ".join(text(declined).split())
    assert package.read_bytes() == before

    accepted = _menu(tmp_path, monkeypatch, f"7\n2\n{package}\n2\nmistranslation\nmajor\ny\n0\n")
    assert accepted.exit_code == 0, text(accepted)
    assert _rows(package)["Hello reader."].review_status == "reviewed"


def test_the_reviewed_epub_is_generated_from_the_menu(tmp_path, monkeypatch, reviewing_ollama):
    source, package = ai_reviewed(tmp_path, reviewing_ollama)
    assert _menu(tmp_path, monkeypatch, f"7\n2\n{package}\n1\na\n0\n").exit_code == 0

    result = _menu(tmp_path, monkeypatch, f"7\n3\n{source}\n{package}\n0\n")

    assert result.exit_code == 0, text(result)
    assert (tmp_path / "book-reviewed.epub").exists()
    assert list(unit_outcomes(tmp_path).values()) == ["human_accepted_ai_suggestion"]


def test_choosing_a_reviewer_model_never_changes_the_translator_model(tmp_path, monkeypatch, reviewing_ollama):
    # A reviewer saved in translator_models.<provider> would silently change the next translation's model.
    config = tmp_path / "config" / "ayvu" / "config.json"
    before = json.loads(config.read_text(encoding="utf-8")) if config.exists() else None
    missing = tmp_path / "missing"

    result = _menu(tmp_path, monkeypatch, f"7\n1\nollama\nreviewer-only-model\n{missing}.epub\n{missing}.csv\n0\n0\n")

    assert result.exit_code == 0, text(result)
    assert "Arquivo não encontrado" in text(result)  # a wrong path keeps the menu open
    after = json.loads(config.read_text(encoding="utf-8")) if config.exists() else None
    assert after == before
    assert "reviewer-only-model" not in json.dumps(after)
