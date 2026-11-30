"""A dry run with OpenAI (#382): no request without a recorded consent; an exact count with one."""
from __future__ import annotations

from ayvu.interfaces.cli import app as cli
from tests.interfaces.cli.test_cli_openai import flat, run
from tests.support.cli_rich_runtime_support import config, isolate, runner, text  # noqa: F401
from tests.support.openai_fakes import KEY, MODEL, openai_wire  # noqa: F401


def dry(tmp_path, *root, policy=("--network-policy", "remote")):
    config(tmp_path, label=None, translator_models={"openai": MODEL})
    return runner.invoke(cli.app, ["--mode", "developer", *root, "translate", str(tmp_path / "book.epub"),
                                   "--translator", "openai", "--source", "en", "--target", "pt", "--dry-run", *policy])


def test_a_dry_run_without_a_recorded_consent_makes_zero_requests_and_stays_approximate(tmp_path, openai_wire):
    from tests.support.cli_translate_project_support import _book

    _book(tmp_path / "book.epub")
    result = dry(tmp_path)
    assert result.exit_code == 0, text(result)
    assert openai_wire.requests == [] and "approximate" in flat(result) and "Nothing was sent" in flat(result)
    assert "Price table 2026-11-21" in flat(result)


def test_with_a_recorded_consent_the_input_is_counted_by_the_provider_and_nothing_is_translated(tmp_path, openai_wire):
    assert run(tmp_path).exit_code == 0  # consent is recorded by the real run
    openai_wire.requests.clear()
    result = dry(tmp_path)
    assert result.exit_code == 0, text(result)
    assert openai_wire.requests and {item["path"] for item in openai_wire.requests} == {"/v1/responses/input_tokens"}
    assert all(item["headers"]["Authorization"] == f"Bearer {KEY}"
               and set(item["body"]) == {"model", "instructions", "input", "text", "reasoning"}
               and item["body"]["reasoning"] == {"effort": "low"} for item in openai_wire.requests)
    output = flat(result)
    assert "Nothing was sent" not in output and (  # #446
        f"The text was sent to api.openai.com only to count its tokens ({len(openai_wire.requests)} requests)") in output
    assert "Tokens in / out (approximate)" not in output and "Tokens in / out (estimated)" in output
    assert KEY not in text(result) and not openai_wire.paths(f"/v1/models/{MODEL}") and not openai_wire.calls


def test_a_recorded_consent_without_the_remote_policy_or_the_key_still_sends_nothing(tmp_path, openai_wire, monkeypatch):
    assert run(tmp_path).exit_code == 0
    openai_wire.requests.clear()
    assert dry(tmp_path, policy=()).exit_code == 0 and openai_wire.requests == []
    monkeypatch.delenv("OPENAI_API_KEY")
    assert dry(tmp_path).exit_code == 0 and openai_wire.requests == []


def test_a_failing_count_falls_back_to_the_estimate_after_one_request(tmp_path, openai_wire):
    assert run(tmp_path).exit_code == 0
    openai_wire.requests.clear()
    openai_wire.count_status = 500
    result = dry(tmp_path)
    assert result.exit_code == 0 and len(openai_wire.requests) == 1 and "approximate" in flat(result)
