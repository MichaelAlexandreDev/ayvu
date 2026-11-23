"""`ayvu perfil BOOK --style/--style-note/--samples` and the root `--style` of a translation (#419), end to end.

The production composition, consent store, LLM core, AI review and ``network.remote_http`` run; only the provider's
server is fake (it answers translations and reviews), and no request leaves the process. HOME, XDG_CONFIG_HOME and
the working directory are isolated.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from ayvu.interfaces.cli import app as cli
from ayvu.projects.store import source_digest
from ayvu.projects.translation_style_store import TranslationStyleStore
from ayvu.providers.llm import STYLE_PROMPTS, StyleChoice
from tests.interfaces.cli.test_cli_remote_consent import consents
from tests.support.cli_rich_runtime_support import isolate, runner, text  # noqa: F401
from tests.support.cli_translate_project_support import _book
from tests.support.remote_fakes import MODEL, fake_remote, wire  # noqa: F401
from tests.support.style_fakes import DIALOGUE, NARRATIVE, FakeStyleModel

REMOTE = ("--translator", "fake_remote", "--network-policy", "remote")
NOTE = "diálogos com travessão, sem tu"


def configure(tmp_path, **values):
    path = tmp_path / "config" / "ayvu" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"books_dir": str(tmp_path / "books"), "default_target_language": "pt",
                                "translator_models": {"fake_remote": MODEL}, **values}))


def book(tmp_path):
    source = tmp_path / "book.epub"
    paragraphs = "".join(f"<p>{item}</p>" for item in (NARRATIVE, *DIALOGUE))
    return source if source.exists() else _book(source, chapter_two=paragraphs)


def perfil(tmp_path, *more, root=(), stdin=None):
    return runner.invoke(cli.app, ["--mode", "developer", *root, "perfil", str(book(tmp_path)), "--source", "en", *more],
                         input=stdin)


def answering(wire, model: FakeStyleModel) -> FakeStyleModel:
    """The wire answers every request the way ``model`` would."""
    def answer(body):
        response = model.complete(SimpleNamespace(system=body["system"], user=body["user"]))
        return {"output": response.text}

    wire.answer = answer
    return model


def saved(tmp_path):
    stored = TranslationStyleStore(tmp_path / "processing").load(source_digest(book(tmp_path))[1], "pt")
    return None if stored is None else stored.choice


def flat(result) -> str:
    return " ".join(text(result).split())


def test_libretranslate_shows_the_glossary_only_notice_and_offers_no_style(tmp_path, wire):
    configure(tmp_path, translator_models={"libretranslate": "local-model-2026"})
    shown = perfil(tmp_path)
    assert shown.exit_code == 0, text(shown)
    assert "nem o estilo de tradução" in flat(shown) and "Estilo de tradução (pt)" not in flat(shown)
    for action in (("--samples",), ("--style", "fluente"), ("--samples", "--dry-run")):
        refused = perfil(tmp_path, *action)
        assert refused.exit_code == 1 and "LibreTranslate segue apenas o glossário" in flat(refused)
    assert wire.requests == [] and saved(tmp_path) is None


def test_style_and_note_are_saved_in_the_book_and_shown(tmp_path, fake_remote, wire):
    configure(tmp_path)
    assert "Equilibrado (equilibrado), o padrão" in flat(perfil(tmp_path, *REMOTE))
    chosen = perfil(tmp_path, *REMOTE, "--style", "EPOCA", "--style-note", NOTE)
    assert chosen.exit_code == 0, text(chosen)
    assert saved(tmp_path) == StyleChoice("epoca", NOTE) and "Estilo salvo" in flat(chosen)
    assert f"Fiel à época (epoca); nota: {NOTE}" in flat(perfil(tmp_path, *REMOTE))
    perfil(tmp_path, *REMOTE, "--style-note", "")
    assert saved(tmp_path) == StyleChoice("epoca") and wire.requests == []


def test_bad_options_are_refused_and_save_nothing(tmp_path, fake_remote, wire):
    configure(tmp_path)
    for options in (("--style", "moderno"), ("--style-note", "x" * 501), ("--style", "fluente", "--samples"),
                    ("--style", "fluente", "--dry-run"), ("--approve", "--samples")):
        result = perfil(tmp_path, *REMOTE, *options)
        assert result.exit_code != 0, options
    assert saved(tmp_path) is None and wire.requests == []


def test_samples_dry_run_prints_the_estimate_and_sends_nothing(tmp_path, fake_remote, wire):
    configure(tmp_path)
    result = perfil(tmp_path, *REMOTE, "--samples", "--dry-run")
    assert result.exit_code == 0, text(result)
    assert "Estimativa das amostras de estilo" in flat(result) and "Nada foi enviado" in flat(result)
    assert "Se toda versão precisar ser refeita" in flat(result)
    assert wire.requests == [] and consents(tmp_path) == []
    assert list((tmp_path / "processing").rglob("project.json")) == []


def test_samples_show_two_passages_in_three_checked_styles_and_save_nothing(tmp_path, fake_remote, wire):
    configure(tmp_path)

    def verdict(style, redo, _source):
        if style == "epoca":
            return ("omission", "major", "drops the barking dog")
        return ("style", "critical", "too modern") if style == "fluente" else ("none", None, None)

    model = answering(wire, FakeStyleModel(verdict))
    result = perfil(tmp_path, *REMOTE, "--samples", root=("--consent-remote",))
    assert result.exit_code == 0, text(result)
    output = flat(result)
    assert "Trecho 1 (narrativo" in output and "Trecho 2 (com diálogo" in output
    assert output.count("[1] Fluente e atual") == 2 and output.count("[2] Equilibrado") == 2
    assert "fluente|PT[" in output and "equilibrado|PT[" in output and "epoca|" not in output
    assert "Fiel à época não é oferecido" in output and "mesmo depois de refazer" in output
    redos = [request for request in model.translations() if "reviewer_note" in json.loads(request.user)]
    assert len(redos) == 2 and all(json.loads(request.user)["reviewer_note"]["reason"] == "drops the barking dog"
                                   for request in redos)
    assert len(wire.requests) == 6 + 2 + len(model.reviews())
    assert saved(tmp_path) is None and not (tmp_path / "cache.sqlite").exists()
    assert not list(tmp_path.rglob("*.v2.sqlite")) and "Uso das amostras de estilo" in output
    assert [item.provider for item in consents(tmp_path)] == ["fake_remote"]


def test_a_failed_review_shows_the_version_unchecked(tmp_path, fake_remote, wire):
    configure(tmp_path)
    answering(wire, FakeStyleModel(fail_reviews=True))
    result = perfil(tmp_path, *REMOTE, "--samples", root=("--consent-remote",))
    assert result.exit_code == 0, text(result)
    assert flat(result).count("não conferida") == 6 and "não é oferecido" not in flat(result)


def test_ctrl_c_on_the_samples_sends_no_further_request(tmp_path, fake_remote, wire):
    configure(tmp_path)
    model = answering(wire, FakeStyleModel(interrupt_after=2))
    result = perfil(tmp_path, *REMOTE, "--samples", root=("--consent-remote",))
    assert result.exit_code == 0, text(result)
    assert "Amostras canceladas" in flat(result) and len(model.requests) == 3 and len(wire.requests) == 3


def test_the_book_s_style_reaches_every_request_and_the_root_option_overrides_it_for_one_run(tmp_path, fake_remote,
                                                                                             wire):
    configure(tmp_path)
    perfil(tmp_path, *REMOTE, "--style", "epoca", "--style-note", NOTE)

    def run(*root):
        start = len(wire.requests)
        result = runner.invoke(cli.app, ["--mode", "developer", "--consent-remote", *root, "translate",
                                         str(book(tmp_path)), "--source", "en", "--target", "pt", *REMOTE,
                                         "--output", str(tmp_path / "out.epub"), "--overwrite", "--cache",
                                         str(tmp_path / "cache.sqlite"), "--retries", "0"])
        assert result.exit_code == 0, text(result)
        return [request["body"] for request in wire.requests[start:]]

    first = run()
    assert first and all(body["system"] == STYLE_PROMPTS["epoca"].system
                         and json.loads(body["user"])["style_note"] == NOTE for body in first)
    assert run() == []  # the same style and note: the cache answers
    override = run("--style", "fluente", "--style-note", "")
    assert override and all(body["system"] == STYLE_PROMPTS["fluente"].system
                            and "style_note" not in json.loads(body["user"]) for body in override)
    assert saved(tmp_path) == StyleChoice("epoca", NOTE)  # the run's option was not saved
