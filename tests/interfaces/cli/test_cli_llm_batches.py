"""A book's LLM units in batches, one chapter at a time, from the CLI (#410), with fakes on the wire.

The production composition, LLM core and adapters run; Anthropic answers through ``HTTPAdapter.send``, Ollama
and LibreTranslate through in-process sessions. HOME, XDG_CONFIG_HOME and the working directory are isolated by
``isolate``.
"""
from __future__ import annotations

import json

import pytest

from ayvu.interfaces.cli import app as cli
from tests.interfaces.cli.test_cli_anthropic import run, usage_rows
from tests.support.anthropic_fakes import USAGE, anthropic_wire  # noqa: F401
from tests.support.cli_rich_runtime_support import Transport, config, isolate, runner, text  # noqa: F401
from tests.support.cli_translate_project_support import _book
from tests.support.ollama_fakes import MODEL
from tests.support.ollama_selection_support import OllamaTransport


def segments(wire) -> list[list[str]]:
    return [[item["text"] for item in json.loads(message["body"]["messages"][0]["content"])["segments"]]
            for message in wire.messages]


def test_by_default_a_chapter_goes_in_one_request_and_each_unit_records_its_share(tmp_path, anthropic_wire):
    result = run(tmp_path)
    assert result.exit_code == 0, text(result)
    sent = segments(anthropic_wire)
    assert any(len(batch) > 1 for batch in sent)
    rows = usage_rows(tmp_path)
    assert len(rows) == sum(map(len, sent)) > len(sent)  # one record per unit, never per call
    # A cache write is billed as input, so each message reports 105; its units share it.
    assert sum(row.input_tokens for row in rows) == (USAGE["input_tokens"] + USAGE["cache_creation_input_tokens"]) * len(sent)
    assert sum(row.output_tokens for row in rows) == USAGE["output_tokens"] * len(sent)


@pytest.mark.parametrize("off", [{"root": ("--no-batch",)}, {"settings": {"anthropic": {"batch": "off"}}}],
                         ids=["flag", "configuration"])
def test_no_batch_sends_one_unit_per_request_as_before(tmp_path, anthropic_wire, off):
    result = run(tmp_path, *off.get("root", ()), settings=off.get("settings"))
    assert result.exit_code == 0, text(result)
    sent = segments(anthropic_wire)
    assert len(sent) > 1 and all(len(batch) == 1 for batch in sent)
    assert all(json.loads(message["body"]["messages"][0]["content"])["segments"][0]["id"] == "s0"
               for message in anthropic_wire.messages)
    assert len(usage_rows(tmp_path)) == len(sent)


def test_batched_and_single_translations_never_serve_each_other(tmp_path, anthropic_wire):
    assert run(tmp_path, "--no-batch").exit_code == 0
    singles = len(anthropic_wire.messages)
    assert run(tmp_path, "--no-batch").exit_code == 0 and len(anthropic_wire.messages) == singles
    assert run(tmp_path).exit_code == 0
    batches = len(anthropic_wire.messages) - singles
    assert 0 < batches < singles  # asked again, in batches
    assert run(tmp_path).exit_code == 0 and len(anthropic_wire.messages) == singles + batches


def test_an_invalid_batch_setting_is_refused_before_any_request(tmp_path, anthropic_wire):
    result = run(tmp_path, settings={"anthropic": {"batch": "book"}})
    assert result.exit_code != 0 and anthropic_wire.requests == []


def ollama(tmp_path, monkeypatch, *root, more=(), session=None):
    config(tmp_path, label=None, translator_models={"ollama": MODEL})
    source = tmp_path / "book.epub"
    if not source.exists():
        _book(source)
    session = session or OllamaTransport()
    monkeypatch.setattr("requests.Session", lambda: session)
    result = runner.invoke(cli.app, ["--mode", "developer", *root, "translate", str(source), "--translator", "ollama",
                                     "--source", "en", "--target", "pt", "--retries", "0",
                                     "--output", str(tmp_path / "out.epub"), "--overwrite", *more])
    return result, session


@pytest.mark.parametrize("root", [(), ("--no-batch",)], ids=["batched", "no_batch"])
def test_a_dry_run_estimates_the_calls_the_same_mode_then_sends(tmp_path, monkeypatch, root):
    dry, session = ollama(tmp_path, monkeypatch, *root, more=("--dry-run",))
    assert dry.exit_code == 0 and session.requests == [], text(dry)
    estimated = int(" ".join(text(dry).replace("│", " ").split()).split("Estimated calls ", 1)[1].split()[0])
    real, session = ollama(tmp_path, monkeypatch, *root, session=session)
    assert real.exit_code == 0, text(real)
    chats = sum(1 for method, _, _ in session.requests if method == "POST")
    assert estimated == chats and (chats == 4 if root else chats < 4)


def test_libretranslate_sends_the_same_requests_with_or_without_no_batch(tmp_path, monkeypatch):
    config(tmp_path)
    source = _book(tmp_path / "book.epub")

    def libretranslate(name, *root):
        session = Transport()
        monkeypatch.setattr("ayvu.providers.libretranslate.client.requests.Session", lambda: session)
        result = runner.invoke(cli.app, ["--mode", "developer", *root, "translate", str(source), "--source", "en",
                                         "--target", "pt", "--url", "http://localhost:5000", "--retries", "0",
                                         "--cache", str(tmp_path / f"{name}.sqlite"),
                                         "--output", str(tmp_path / f"{name}.epub")])
        assert result.exit_code == 0, text(result)
        return session.requests

    plain = libretranslate("plain")
    assert any(method == "POST" for method, _, _ in plain)
    assert libretranslate("flagged", "--no-batch") == plain
