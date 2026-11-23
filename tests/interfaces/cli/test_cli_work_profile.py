"""`ayvu perfil BOOK` (#418), end to end with a fake remote adapter and an instrumented wire.

The production composition, consent store, LLM core and ``network.remote_http`` run; only the provider's server
is fake, and no request leaves the process. HOME, XDG_CONFIG_HOME and the working directory are isolated.
"""
from __future__ import annotations

import json
import sys

from ayvu.interfaces.cli import app as cli
from ayvu.projects.store import source_digest
from ayvu.projects.work_profile_store import WorkProfileStore
from tests.interfaces.cli.test_cli_remote_consent import consents
from tests.support.cli_rich_runtime_support import isolate, runner, text  # noqa: F401
from tests.support.cli_translate_project_support import _book
from tests.support.remote_fakes import MODEL, RETENTION, fake_remote, wire  # noqa: F401
from tests.support.work_profile_fakes import profile_answer, work_profile

REMOTE = ("--translator", "fake_remote", "--network-policy", "remote")


def configure(tmp_path, **values):
    path = tmp_path / "config" / "ayvu" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"books_dir": str(tmp_path / "books"), "default_target_language": "pt",
                                "translator_models": {"fake_remote": MODEL}, **values}))


def book(tmp_path, name="book.epub"):
    source = tmp_path / name
    return source if source.exists() else _book(source, chapter_two="<p>SAMPLE-MARK Goodbye reader.</p>")


def perfil(tmp_path, *more, root=(), mode="developer", stdin=None, source=None):
    source = source or book(tmp_path)
    return runner.invoke(cli.app, ["--mode", mode, *root, "perfil", str(source), "--source", "en", *more], input=stdin)


def stored(tmp_path, source=None):
    _size, digest = source_digest(source or book(tmp_path))
    return WorkProfileStore(tmp_path / "processing").load(digest, "pt")


def answering(*answers):
    """Wire steps that answer a profile request with these model outputs."""
    return [lambda body, answer=answer: (200, {"output": answer}, {}) for answer in answers]


def flat(result) -> str:
    return " ".join(text(result).split())


def test_libretranslate_shows_the_glossary_only_notice_and_offers_no_profile(tmp_path, wire):
    configure(tmp_path, translator_models={"libretranslate": "local-model-2026"})
    shown = perfil(tmp_path)
    assert shown.exit_code == 0, text(shown)
    assert "LibreTranslate segue apenas o glossário" in flat(shown) and "não tem perfil da obra" in flat(shown)
    refused = perfil(tmp_path, "--generate")
    assert refused.exit_code == 1 and "LibreTranslate segue apenas o glossário" in flat(refused)
    assert wire.requests == [] and stored(tmp_path).draft is None


def test_a_dry_run_prints_the_estimate_and_sends_nothing(tmp_path, fake_remote, wire):
    configure(tmp_path)
    result = perfil(tmp_path, *REMOTE, "--generate", "--dry-run")
    assert result.exit_code == 0, text(result)
    assert "Estimativa do perfil da obra" in flat(result) and "Nada foi enviado" in flat(result)
    assert wire.requests == [] and consents(tmp_path) == [] and stored(tmp_path).draft is None
    assert list((tmp_path / "processing").rglob("project.json")) == []


def test_generate_writes_a_draft_that_no_translation_sends_before_approve(tmp_path, fake_remote, wire):
    configure(tmp_path)
    wire.script = answering(profile_answer())
    generated = perfil(tmp_path, *REMOTE, "--generate", root=("--consent-remote",))
    assert generated.exit_code == 0, text(generated)
    assert len(wire.requests) == 1
    request = wire.requests[0]["body"]
    user = json.loads(request["user"])
    assert user["title"] == "My Title" and user["target_language"] == "pt"
    assert any("SAMPLE-MARK" in passage for passage in user["sample"]) and "SAMPLE-MARK" not in request["system"]
    assert "never prescribe a translation style" in request["system"]
    assert stored(tmp_path).draft.profile == work_profile() and stored(tmp_path).approved is None
    assert stored(tmp_path).draft.generated_by == f"fake_remote:{MODEL}"
    assert "Rascunho salvo" in flat(generated) and "Balela" in flat(generated)
    shown = perfil(tmp_path)
    assert "Rascunho do perfil da obra" in flat(shown) and "não é enviado antes de --approve" in flat(shown)
    assert [item.provider for item in consents(tmp_path)] == ["fake_remote"]


def test_a_remote_generation_without_consent_is_refused_and_sends_nothing(tmp_path, fake_remote, wire):
    configure(tmp_path)
    refused = perfil(tmp_path, *REMOTE, "--generate")
    assert refused.exit_code == 1, text(refused)
    assert "needs your consent. Nothing was sent." in flat(refused)
    assert wire.requests == [] and consents(tmp_path) == [] and stored(tmp_path).draft is None
    asked = perfil(tmp_path, *REMOTE, "--generate", mode="common", stdin="n\n")
    assert asked.exit_code == 1 and "Uma amostra do texto visível do livro" in flat(asked) and RETENTION in flat(asked)
    assert wire.requests == []


def test_the_cost_cap_stops_the_generation_before_the_request(tmp_path, fake_remote, wire):
    configure(tmp_path, prices={"fake_remote": {MODEL: {"input": "1000", "output": "1000"}}})
    stopped = perfil(tmp_path, *REMOTE, "--generate", "--max-cost", "0.01", root=("--consent-remote",))
    assert stopped.exit_code == 1, text(stopped)
    assert "não cabe no limite de custo" in flat(stopped) and "of the $0.01 cap (--max-cost)" in flat(stopped)
    assert wire.requests == [] and stored(tmp_path).draft is None


def test_a_cap_without_a_known_price_is_refused_before_anything(tmp_path, fake_remote, wire):
    configure(tmp_path)
    refused = perfil(tmp_path, *REMOTE, "--generate", "--max-cost", "1", root=("--consent-remote",))
    assert refused.exit_code == 1 and "cannot be enforced" in flat(refused)
    assert wire.requests == [] and consents(tmp_path) == []


def test_a_malformed_answer_leaves_no_draft_and_quotes_nothing(tmp_path, fake_remote, wire):
    configure(tmp_path)
    wire.script = answering(profile_answer(dialogue_convention="SAMPLE-MARK travessão ou aspas"))
    failed = perfil(tmp_path, *REMOTE, "--generate", root=("--consent-remote",))
    assert failed.exit_code == 1, text(failed)
    assert "não seguiu o formato do perfil" in flat(failed) and "Nenhum rascunho foi salvo" in flat(failed)
    assert "SAMPLE-MARK" not in text(failed) and stored(tmp_path).draft is None


def test_approve_then_every_translation_of_this_book_carries_the_profile_and_others_do_not(tmp_path, fake_remote,
                                                                                          wire):
    configure(tmp_path)
    wire.script = answering(profile_answer())
    assert perfil(tmp_path, *REMOTE, "--generate", root=("--consent-remote",)).exit_code == 0
    approved = perfil(tmp_path, "--approve")
    assert approved.exit_code == 0 and "Perfil aprovado" in flat(approved), text(approved)
    assert stored(tmp_path).approved.profile == work_profile() and stored(tmp_path).draft is None
    other = _book(tmp_path / "other.epub", chapter_two="<p>Another book.</p>")
    for source, output in ((book(tmp_path), "out.epub"), (other, "other-out.epub")):
        before = len(wire.requests)
        result = runner.invoke(cli.app, ["--mode", "developer", "--consent-remote", "translate", str(source),
                                         "--source", "en", "--target", "pt", *REMOTE, "--output",
                                         str(tmp_path / output), "--cache", str(tmp_path / "cache.sqlite")])
        assert result.exit_code == 0, text(result)
        users = [json.loads(item["body"]["user"]) for item in wire.requests[before:]]
        assert users and all(("work_profile" in user) == (source == book(tmp_path)) for user in users)
    assert json.loads(wire.requests[1]["body"]["user"])["work_profile"] == work_profile().to_mapping()


def editor(tmp_path, old: str, new: str) -> str:
    script = tmp_path / "editor.py"
    script.write_text("import pathlib, sys\npath = pathlib.Path(sys.argv[1])\n"
                      f"path.write_text(path.read_text().replace({old!r}, {new!r}))\n")
    return f"{sys.executable} {script}"


def seed(tmp_path):
    _size, digest = source_digest(book(tmp_path))
    WorkProfileStore(tmp_path / "processing").save_draft(digest, "pt", work_profile(), f"fake_remote:{MODEL}")


def test_an_invalid_edit_is_refused_with_the_field_and_the_draft_stays(tmp_path, fake_remote, monkeypatch):
    configure(tmp_path)
    seed(tmp_path)
    before = stored(tmp_path).draft
    monkeypatch.setenv("EDITOR", editor(tmp_path, '"em_dash"', '"aspas"'))
    monkeypatch.delenv("VISUAL", raising=False)
    refused = perfil(tmp_path, "--edit")
    assert refused.exit_code == 1 and "dialogue_convention" in flat(refused), text(refused)
    assert stored(tmp_path).draft == before


def test_a_valid_edit_becomes_the_draft_and_clear_removes_everything(tmp_path, fake_remote, monkeypatch):
    configure(tmp_path)
    seed(tmp_path)
    monkeypatch.setenv("EDITOR", editor(tmp_path, '"em_dash"', '"quotes"'))
    monkeypatch.delenv("VISUAL", raising=False)
    edited = perfil(tmp_path, "--edit")
    assert edited.exit_code == 0 and "Rascunho atualizado" in flat(edited), text(edited)
    assert stored(tmp_path).draft.profile.dialogue_convention == "quotes"
    assert stored(tmp_path).draft.generated_by == "edited"
    monkeypatch.setenv("EDITOR", editor(tmp_path, "nothing", "nothing"))
    assert "Nada foi salvo" in flat(perfil(tmp_path, "--edit"))
    cleared = perfil(tmp_path, "--clear")
    assert cleared.exit_code == 0 and "removido" in flat(cleared)
    assert stored(tmp_path).draft is None and stored(tmp_path).approved is None


def test_conflicting_actions_and_approve_without_a_draft_are_refused(tmp_path, fake_remote):
    configure(tmp_path)
    assert perfil(tmp_path, "--approve", "--clear").exit_code == 1
    assert perfil(tmp_path, "--dry-run").exit_code == 1
    refused = perfil(tmp_path, "--approve")
    assert refused.exit_code == 1 and "Não há rascunho para aprovar" in flat(refused)
