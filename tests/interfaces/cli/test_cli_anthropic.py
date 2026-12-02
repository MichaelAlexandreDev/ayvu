"""Translating with Anthropic from the CLI, end to end, with a fake server on the wire (#381).

The production composition, consent store, LLM core, ``network.remote_http`` and the Anthropic adapter all run;
only ``HTTPAdapter.send`` is replaced. HOME, XDG_CONFIG_HOME and the working directory are isolated by ``isolate``.
"""
from __future__ import annotations

import json
import math
from decimal import Decimal

import pytest

from ayvu.interfaces.cli import app as cli
from ayvu.translation.document_bindings import ANSWER_RETRIES
from ayvu.jobs.model import JobState
from ayvu.projects.schema import open_provider_usage
from ayvu.projects.store import ProjectJsonRepository
from tests.support.anthropic_fakes import KEY, MODEL, USAGE, anthropic_wire, message  # noqa: F401
from tests.support.cli_rich_runtime_support import config, isolate, records, runner, text  # noqa: F401
from tests.support.cli_translate_project_support import _book, _jobs

SPEND = {"type": "error", "error": {"type": "rate_limit_error", "details": {"error_code": "enforced_spend_limit_reached"}}}


def run(tmp_path, *root, more=(), settings=None, **values):
    config(tmp_path, label=None, translator_models={"anthropic": MODEL},
           **({"translator_settings": settings} if settings else {}), **values)
    source = tmp_path / "book.epub"
    if not source.exists():
        _book(source)
    return runner.invoke(cli.app, ["--mode", "developer", "--consent-remote", *root, "translate", str(source),
                                   "--translator", "anthropic", "--network-policy", "remote", "--source", "en",
                                   "--target", "pt", "--retries", "0", "--cache", str(tmp_path / "cache.sqlite"),
                                   "--output", str(tmp_path / "out.epub"), "--overwrite", *more])


def keys(node):
    if isinstance(node, dict):
        return set(node) | {key for value in node.values() for key in keys(value)}
    return {key for value in node for key in keys(value)} if isinstance(node, list) else set()


def usage_rows(tmp_path):
    rows, projects = [], ProjectJsonRepository(tmp_path / "processing")
    for job in _jobs(tmp_path):
        paths = projects.resolve_database_paths(job.request.project_id)
        rows += open_provider_usage(paths.database, paths.backups, job.request.project_id).records(job.job_id)
    return rows


def flat(result):
    return " ".join(text(result).replace("│", " ").split())


@pytest.mark.parametrize("character", ["\u200b", "\u2019"])
def test_an_unusable_header_credential_fails_before_any_request(tmp_path, anthropic_wire, monkeypatch, character):
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY + character)
    result = run(tmp_path)
    assert result.exit_code == 1 and anthropic_wire.requests == []
    assert "credential" in flat(result) and "ANTHROPIC_API_KEY" in flat(result)
    assert KEY not in text(result) and "Traceback" not in text(result)


def test_a_run_translates_through_the_messages_api_and_records_usage_and_cost(tmp_path, anthropic_wire):
    result = run(tmp_path, "--no-batch")  # one unit per request, so one record per message (#410)
    assert result.exit_code == 0, text(result)
    assert [item["path"] for item in anthropic_wire.requests][0] == f"/v1/models/{MODEL}"
    assert [item["method"] for item in anthropic_wire.requests[:1]] == ["GET"] and len(anthropic_wire.paths(f"/v1/models/{MODEL}")) == 1
    assert anthropic_wire.messages and all(item["url"] == "https://api.anthropic.com/v1/messages" for item in anthropic_wire.messages)
    for item in anthropic_wire.requests:
        assert item["headers"]["x-api-key"] == KEY and item["headers"]["anthropic-version"] == "2026-10-21"
        assert item["headers"]["content-type"] == "application/json" and item["proxies"] == {} and item["verify"] is True
    for item in anthropic_wire.messages:
        body = item["body"]
        assert not {"temperature", "top_p", "top_k", "thinking", "fallbacks", "cache_control"} & keys(body)
        assert set(body) == {"model", "max_tokens", "system", "messages", "output_config"} and body["model"] == MODEL
        assert body["output_config"]["effort"] == "low" and body["output_config"]["format"]["schema"]["additionalProperties"] is False
    job = next(job for job in _jobs(tmp_path) if job.request.command_type == "translate_project")
    assert job.state is JobState.VALIDATED
    assert {(r.producer.provider, r.producer.model) for r in records(tmp_path, job)} == {("anthropic", f"declared:{MODEL}")}
    rows = usage_rows(tmp_path)
    assert len(rows) == len(anthropic_wire.messages)
    assert {(row.input_tokens, row.output_tokens, row.cached_input_tokens) for row in rows} == {(105, 40, 7)}
    expected = math.ceil(Decimal(105) * 2 + Decimal(40) * 10 + Decimal(7) * Decimal("0.1"))
    assert {(row.cost_micro_usd, row.price_version, row.price_source) for row in rows} == {(expected, "2026-11-21", "table")}
    assert "Price table 2026-11-21" in flat(result) and "api.anthropic.com" in flat(result)


def test_the_key_appears_nowhere(tmp_path, anthropic_wire):
    anthropic_wire.script = [(401, {"error": {"message": KEY}}, {})] * 3
    for result in (run(tmp_path), run(tmp_path, more=("--workers", "1"))):
        assert KEY not in text(result)
    anthropic_wire.script = []
    result = run(tmp_path)
    assert result.exit_code == 0 and KEY not in text(result)
    leaked = [path for path in tmp_path.rglob("*") if path.is_file() and KEY.encode() in path.read_bytes()]
    assert leaked == []


def test_effort_defaults_to_low_and_the_configuration_changes_it_and_the_cache_identity(tmp_path, anthropic_wire):
    assert run(tmp_path).exit_code == 0
    first = len(anthropic_wire.messages)
    assert {item["body"]["output_config"]["effort"] for item in anthropic_wire.messages} == {"low"}
    assert run(tmp_path).exit_code == 0 and len(anthropic_wire.messages) == first  # same identity: all from the cache
    assert run(tmp_path, settings={"anthropic": {"effort": "high"}}).exit_code == 0
    later = anthropic_wire.messages[first:]
    assert later and {item["body"]["output_config"]["effort"] for item in later} == {"high"}  # new identity: asked again


def test_an_invalid_effort_is_refused_before_any_request(tmp_path, anthropic_wire):
    result = run(tmp_path, settings={"anthropic": {"effort": "ultra"}})
    assert result.exit_code != 0 and anthropic_wire.requests == []


def test_a_429_with_retry_after_is_waited_out_by_the_core(tmp_path, anthropic_wire):
    anthropic_wire.script = [(429, {"error": {"type": "rate_limit_error"}}, {"retry-after": "0"})]
    assert run(tmp_path, "--no-batch").exit_code == 0
    assert len(anthropic_wire.messages) > len(usage_rows(tmp_path))  # the waited call was sent twice, billed once


@pytest.mark.parametrize("status", [500, 529])
def test_a_server_failure_stops_the_job_without_the_key(tmp_path, anthropic_wire, status):
    anthropic_wire.script = [(status, {"error": {"type": "overloaded_error", "message": KEY}}, {})] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and KEY not in text(result) and not (tmp_path / "out.epub").exists()


@pytest.mark.parametrize("status", [400, 404, 413])
def test_a_permanent_rejection_is_not_retried(tmp_path, anthropic_wire, status):
    anthropic_wire.script = [(status, {"error": {"type": "invalid_request_error"}}, {})] * 60
    assert run(tmp_path).exit_code != 0
    assert len(anthropic_wire.messages) == 1


@pytest.mark.parametrize("status,headers", [(429, {}), (402, {}), (429, {"retry-after": "5"})])
def test_a_spend_limit_is_permanent_and_never_waited(tmp_path, anthropic_wire, status, headers):
    anthropic_wire.script = [(status, SPEND, headers)] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and len(anthropic_wire.messages) == 1 and KEY not in text(result)


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_fails_without_retry_and_never_quotes_it(tmp_path, anthropic_wire, status):
    anthropic_wire.script = [(status, {"error": {"type": "authentication_error", "message": KEY}}, {})] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and len(anthropic_wire.messages) == 1 and KEY not in text(result)


def test_a_refusal_with_empty_content_or_a_category_is_not_retried_and_shows_no_text(tmp_path, anthropic_wire):
    for content in ([], [{"type": "text", "text": "REFUSAL-TEXT-SECRET"}]):
        anthropic_wire.requests.clear()
        anthropic_wire.script = [lambda body, c=content: (200, message(
            body, stop="refusal", content=c) | {"stop_details": {"category": "cyber"}}, {})] * 60
        result = run(tmp_path)
        assert result.exit_code != 0 and "REFUSAL-TEXT-SECRET" not in text(result)
        assert len(anthropic_wire.messages) == 1


def test_a_truncated_or_invalid_answer_for_a_single_unit_fails_the_job_without_publishing(tmp_path, anthropic_wire):
    # Each request here holds one unit, so the core has no smaller piece to retry with (its own tests cover that).
    for index, step in enumerate((lambda body: (200, message(body, stop="max_tokens", text="{"), {}),
                 lambda body: (200, message(body, text="not json"), {}),
                 lambda body: (200, message(body, text='{"translations": []}'), {}))):
        anthropic_wire.requests.clear()
        anthropic_wire.script = [step] * 80
        result = run(tmp_path, "--no-batch", settings={"anthropic": {"effort": "max"}}, more=("--overwrite",))
        assert result.exit_code != 0 and not (tmp_path / "out.epub").exists() and KEY not in text(result)
        # A cut-off answer is never retried for a single unit; a broken one is asked again, whole (#465).
        assert len(anthropic_wire.messages) == (1 if index == 0 else 1 + ANSWER_RETRIES)


def test_an_answer_from_another_model_is_rejected(tmp_path, anthropic_wire):
    anthropic_wire.script = [lambda body: (200, message(body, model="claude-haiku-5-5"), {})] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and not (tmp_path / "out.epub").exists()
    # The answer's tokens are not trusted from another producer: the call is recorded as unknown, never priced.
    assert {(row.input_tokens, row.cost_micro_usd) for row in usage_rows(tmp_path)} == {(None, None)}


def test_the_model_check_fails_early_on_an_unknown_model_or_a_bad_key(tmp_path, anthropic_wire):
    anthropic_wire.model_status = 404
    result = run(tmp_path)
    assert result.exit_code != 0 and "does not know that model" in flat(result) and anthropic_wire.messages == []
    anthropic_wire.model_status = 401
    result = run(tmp_path)
    assert "credential was rejected" in flat(result) and anthropic_wire.messages == [] and KEY not in text(result)
    assert not (tmp_path / "out.epub").exists()


def test_the_models_limits_bound_the_request(tmp_path, anthropic_wire):
    anthropic_wire.model_limits = {"max_input_tokens": 1_000_000, "max_tokens": 1234}
    assert run(tmp_path).exit_code == 0
    assert {item["body"]["max_tokens"] for item in anthropic_wire.messages} == {1234}


def test_without_the_remote_policy_or_the_key_nothing_is_sent(tmp_path, anthropic_wire, monkeypatch):
    result = run(tmp_path, more=())
    assert result.exit_code == 0
    anthropic_wire.requests.clear()
    source = tmp_path / "book.epub"
    base = ["--mode", "developer", "--consent-remote", "translate", str(source), "--translator", "anthropic",
            "--source", "en", "--target", "pt", "--output", str(tmp_path / "o2.epub")]
    refused = runner.invoke(cli.app, base)  # the default network policy allows loopback only
    assert refused.exit_code != 0 and anthropic_wire.requests == []
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    refused = runner.invoke(cli.app, [*base, "--network-policy", "remote"])
    assert refused.exit_code != 0 and "ANTHROPIC_API_KEY" in text(refused) and anthropic_wire.requests == []


def test_an_environment_proxy_and_base_url_are_ignored(tmp_path, anthropic_wire, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://evil.test")
    assert run(tmp_path).exit_code == 0
    assert {item["url"].split("/")[2] for item in anthropic_wire.requests} == {"api.anthropic.com"}
    assert all(item["proxies"] == {} for item in anthropic_wire.requests)


def test_max_cost_uses_the_anthropic_table_prices(tmp_path, anthropic_wire):
    refused = run(tmp_path, "--max-cost", "0.01")  # one call's worst case alone is more than a cent
    assert refused.exit_code != 0 and anthropic_wire.messages == []
    allowed = run(tmp_path, "--max-cost", "5")
    assert allowed.exit_code == 0, text(allowed)
    assert "cap" in flat(allowed).lower()


def test_an_alias_answered_with_its_canonical_id_translates_and_the_alias_stays_the_label(tmp_path, anthropic_wire):
    alias = "claude-sonnet-latest"
    anthropic_wire.canonical = {alias: MODEL}
    config(tmp_path, label=None, translator_models={"anthropic": alias})
    source = tmp_path / "book.epub"
    _book(source)
    result = runner.invoke(cli.app, ["--mode", "developer", "--consent-remote", "translate", str(source),
                                     "--translator", "anthropic", "--network-policy", "remote", "--source", "en",
                                     "--target", "pt", "--retries", "0", "--cache", str(tmp_path / "cache.sqlite"),
                                     "--output", str(tmp_path / "out.epub")])
    assert result.exit_code == 0, text(result)
    assert {item["body"]["model"] for item in anthropic_wire.messages} == {alias}
    job = next(job for job in _jobs(tmp_path) if job.request.command_type == "translate_project")
    assert {(r.producer.provider, r.producer.model) for r in records(tmp_path, job)} == {("anthropic", f"declared:{alias}")}
    # Each message reports 105 input tokens; a batch's units share them (#410).
    assert sum(row.input_tokens for row in usage_rows(tmp_path)) == 105 * len(anthropic_wire.messages)


def test_a_third_id_is_rejected_even_when_an_alias_has_a_canonical_id(tmp_path, anthropic_wire):
    alias = "claude-sonnet-latest"
    anthropic_wire.canonical = {alias: MODEL}
    anthropic_wire.script = [lambda body: (200, message(body, model="claude-haiku-5-5"), {})] * 60
    config(tmp_path, label=None, translator_models={"anthropic": alias})
    source = tmp_path / "book.epub"
    _book(source)
    result = runner.invoke(cli.app, ["--mode", "developer", "--consent-remote", "translate", str(source),
                                     "--translator", "anthropic", "--network-policy", "remote", "--source", "en",
                                     "--target", "pt", "--retries", "0", "--cache", str(tmp_path / "cache.sqlite"),
                                     "--output", str(tmp_path / "out.epub")])
    assert result.exit_code != 0 and not (tmp_path / "out.epub").exists()
