"""Translating with OpenAI from the CLI, end to end, with a fake server on the wire (#382).

The production composition, consent store, LLM core, ``network.remote_http`` and the OpenAI adapter all run;
only ``HTTPAdapter.send`` is replaced. HOME, XDG_CONFIG_HOME and the working directory are isolated by ``isolate``.
"""
from __future__ import annotations

import json
import math
from decimal import Decimal

import pytest

from ayvu.composition.builders import remote
from ayvu.interfaces.cli import app as cli
from ayvu.translation.document_bindings import ANSWER_RETRIES
from ayvu.jobs.model import JobState
from ayvu.projects.schema import open_provider_usage
from ayvu.projects.store import ProjectJsonRepository
from ayvu.providers.openai.adapter import OpenAiAdapter
from tests.support.cli_rich_runtime_support import config, isolate, records, runner, text  # noqa: F401
from tests.support.cli_translate_project_support import _book, _jobs
from tests.support.openai_fakes import FORBIDDEN, KEY, MODEL, OpenAiWire, openai_wire, response  # noqa: F401

SPEND_CODES = ["credit_balance_exhausted", "organization_spend_limit_exceeded", "project_spend_limit_exceeded",
               "organization_usage_limit_exceeded"]


def invoke(tmp_path, model, *root, more=(), settings=None, **values):
    config(tmp_path, label=None, translator_models={"openai": model},
           **({"translator_settings": settings} if settings else {}), **values)
    source = tmp_path / "book.epub"
    if not source.exists():
        _book(source)
    return runner.invoke(cli.app, ["--mode", "developer", "--consent-remote", *root, "translate", str(source),
                                   "--translator", "openai", "--network-policy", "remote", "--source", "en",
                                   "--target", "pt", "--retries", "0", "--cache", str(tmp_path / "cache.sqlite"),
                                   "--output", str(tmp_path / "out.epub"), "--overwrite", *more])


def run(tmp_path, *root, more=(), settings=None, **values):
    return invoke(tmp_path, MODEL, *root, more=more, settings=settings, **values)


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
def test_an_unusable_header_credential_fails_before_any_request(tmp_path, openai_wire, monkeypatch, character):
    monkeypatch.setenv("OPENAI_API_KEY", KEY + character)
    result = run(tmp_path)
    assert result.exit_code == 1 and openai_wire.requests == []
    assert "credential" in flat(result) and "OPENAI_API_KEY" in flat(result)
    assert KEY not in text(result) and "Traceback" not in text(result)


def test_a_run_translates_through_the_responses_api_and_records_usage_and_cost(tmp_path, openai_wire):
    result = run(tmp_path, "--no-batch")  # one unit per request, so one record per call (#410)
    assert result.exit_code == 0, text(result)
    assert openai_wire.requests[0]["path"] == f"/v1/models/{MODEL}" and openai_wire.requests[0]["method"] == "GET"
    assert len(openai_wire.paths(f"/v1/models/{MODEL}")) == 1
    assert openai_wire.calls and all(item["url"] == "https://api.openai.com/v1/responses" for item in openai_wire.calls)
    for item in openai_wire.requests:
        assert item["headers"]["Authorization"] == f"Bearer {KEY}" and "x-api-key" not in item["headers"]
        assert item["headers"]["content-type"] == "application/json" and item["proxies"] == {} and item["verify"] is True
        assert not {name for name in item["headers"] if name.lower().startswith("openai-")}
    for item in openai_wire.calls:
        body = item["body"]
        assert not FORBIDDEN & keys(body) and body["store"] is False and body["prompt_cache_options"] == {"mode": "explicit"}
        assert set(body) == {"model", "instructions", "input", "max_output_tokens", "text", "reasoning", "store",
                             "prompt_cache_options"} and body["model"] == MODEL and body["max_output_tokens"] == 8192
        assert body["reasoning"] == {"effort": "low"} and body["text"]["format"]["strict"] is True
        assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["name"]
        assert body["text"]["format"]["schema"]["additionalProperties"] is False
    job = next(job for job in _jobs(tmp_path) if job.request.command_type == "translate_project")
    assert job.state is JobState.VALIDATED
    assert {(r.producer.provider, r.producer.model) for r in records(tmp_path, job)} == {("openai", f"declared:{MODEL}")}
    rows = usage_rows(tmp_path)
    assert len(rows) == len(openai_wire.calls)
    assert {(row.input_tokens, row.output_tokens, row.cached_input_tokens) for row in rows} == {(98, 40, 7)}
    expected = math.ceil(Decimal(98) * 2 + Decimal(40) * 10 + Decimal(7) * Decimal("0.1"))
    assert {(row.cost_micro_usd, row.price_version, row.price_source) for row in rows} == {(expected, "2026-11-21", "table")}
    assert "Price table 2026-11-21" in flat(result) and "api.openai.com" in flat(result)


def test_the_key_appears_nowhere(tmp_path, openai_wire):
    openai_wire.script = [(401, {"error": {"message": KEY, "code": "invalid_api_key"}}, {})] * 3
    for result in (run(tmp_path), run(tmp_path, more=("--workers", "1"))):
        assert KEY not in text(result)
    openai_wire.script = []
    result = run(tmp_path)
    assert result.exit_code == 0 and KEY not in text(result)
    assert [path for path in tmp_path.rglob("*") if path.is_file() and KEY.encode() in path.read_bytes()] == []


def test_effort_defaults_to_low_and_the_configuration_changes_it_and_the_cache_identity(tmp_path, openai_wire):
    assert run(tmp_path).exit_code == 0
    first = len(openai_wire.calls)
    assert {item["body"]["reasoning"]["effort"] for item in openai_wire.calls} == {"low"}
    assert run(tmp_path).exit_code == 0 and len(openai_wire.calls) == first  # same identity: all from the cache
    assert run(tmp_path, settings={"openai": {"effort": "high"}}).exit_code == 0
    later = openai_wire.calls[first:]
    assert later and {item["body"]["reasoning"]["effort"] for item in later} == {"high"}  # new identity: asked again


@pytest.mark.parametrize("effort", ["none", "minimal", "ultra"])
def test_an_invalid_effort_is_refused_before_any_request(tmp_path, openai_wire, effort):
    result = run(tmp_path, settings={"openai": {"effort": effort}})
    assert result.exit_code != 0 and openai_wire.requests == []


def test_a_429_with_retry_after_is_waited_out_by_the_core(tmp_path, openai_wire):
    openai_wire.script = [(429, {"error": {"code": "rate_limit_exceeded"}}, {"retry-after": "0"})]
    assert run(tmp_path, "--no-batch").exit_code == 0
    assert len(openai_wire.calls) > len(usage_rows(tmp_path))  # the waited call was sent twice, billed once


def test_slow_down_is_waited_out_like_a_rate_limit(tmp_path, openai_wire):
    openai_wire.script = [(429, {"error": {"code": "slow_down"}}, {"retry-after": "0"})]
    assert run(tmp_path, "--no-batch").exit_code == 0
    assert len(openai_wire.calls) > len(usage_rows(tmp_path))


@pytest.mark.parametrize("status,code", [(500, "server_error"), (503, "server_is_overloaded")])
def test_a_server_failure_stops_the_job_without_the_key(tmp_path, openai_wire, status, code):
    openai_wire.script = [(status, {"error": {"code": code, "message": KEY}}, {})] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and KEY not in text(result) and not (tmp_path / "out.epub").exists()


@pytest.mark.parametrize("status", [400, 404])
def test_a_permanent_rejection_is_not_retried(tmp_path, openai_wire, status):
    openai_wire.script = [(status, {"error": {"code": "invalid_request_error"}}, {})] * 60
    assert run(tmp_path).exit_code != 0
    assert len(openai_wire.calls) == 1


@pytest.mark.parametrize("code", SPEND_CODES)
@pytest.mark.parametrize("headers", [{}, {"retry-after": "5"}])
def test_every_spend_or_credit_limit_is_permanent_and_never_waited(tmp_path, openai_wire, code, headers):
    openai_wire.script = [(429, {"error": {"code": code, "message": KEY}}, headers)] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and len(openai_wire.calls) == 1 and KEY not in text(result)


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_fails_without_retry_and_never_quotes_it(tmp_path, openai_wire, status):
    openai_wire.script = [(status, {"error": {"code": "invalid_api_key", "message": KEY}}, {})] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and len(openai_wire.calls) == 1 and KEY not in text(result)


def test_a_refusal_part_or_a_content_filter_is_not_retried_and_shows_no_text(tmp_path, openai_wire):
    refusal = [{"type": "message", "content": [{"type": "refusal", "refusal": "REFUSAL-TEXT-SECRET"}]}]
    steps = [lambda body: (200, response(body, output=refusal), {}),
             lambda body: (200, response(body, status="incomplete", incomplete={"reason": "content_filter"},
                                         output=[{"type": "message", "content": [
                                             {"type": "output_text", "text": "REFUSAL-TEXT-SECRET"}]}]), {})]
    for step in steps:
        openai_wire.requests.clear()
        openai_wire.script = [step] * 60
        result = run(tmp_path)
        assert result.exit_code != 0 and "REFUSAL-TEXT-SECRET" not in text(result) and not (tmp_path / "out.epub").exists()
        assert len(openai_wire.calls) == 1


def test_a_truncated_or_invalid_answer_for_a_single_unit_fails_the_job_without_publishing(tmp_path, openai_wire):
    # Each request here holds one unit, so the core has no smaller piece to retry with (its own tests cover that).
    for index, step in enumerate((lambda body: (200, response(body, status="incomplete", incomplete={"reason": "max_output_tokens"},
                                             output=[]), {}),
                 lambda body: (200, response(body, text="not json"), {}),
                 lambda body: (200, response(body, text='{"translations": []}'), {}))):
        openai_wire.requests.clear()
        openai_wire.script = [step] * 80
        result = run(tmp_path, "--no-batch", settings={"openai": {"effort": "max"}})
        assert result.exit_code != 0 and not (tmp_path / "out.epub").exists() and KEY not in text(result)
        # A cut-off answer is never retried for a single unit; a broken one is asked again, whole (#465).
        assert len(openai_wire.calls) == (1 if index == 0 else 1 + ANSWER_RETRIES)


def test_an_answer_from_another_model_is_rejected_and_its_tokens_are_not_trusted(tmp_path, openai_wire):
    openai_wire.script = [lambda body: (200, response(body, model="gpt-6-luna"), {})] * 60
    result = run(tmp_path)
    assert result.exit_code != 0 and not (tmp_path / "out.epub").exists()
    assert {(row.input_tokens, row.cost_micro_usd) for row in usage_rows(tmp_path)} == {(None, None)}


def test_a_dated_snapshot_of_the_requested_name_translates_and_the_name_stays_the_label(tmp_path, openai_wire):
    openai_wire.snapshots = {MODEL: f"{MODEL}-2026-06-01"}
    result = run(tmp_path)
    assert result.exit_code == 0, text(result)
    assert {item["body"]["model"] for item in openai_wire.calls} == {MODEL}
    job = next(job for job in _jobs(tmp_path) if job.request.command_type == "translate_project")
    assert {(r.producer.provider, r.producer.model) for r in records(tmp_path, job)} == {("openai", f"declared:{MODEL}")}


def test_a_dated_request_accepts_only_exactly_itself(tmp_path, openai_wire):
    dated = f"{MODEL}-2026-06-01"
    assert invoke(tmp_path, dated).exit_code == 0
    assert {item["body"]["model"] for item in openai_wire.calls} == {dated}
    openai_wire.script = [lambda body: (200, response(body, model=f"{MODEL}-2026-07-01"), {})] * 60
    assert invoke(tmp_path, dated, more=("--cache", str(tmp_path / "fresh.sqlite"))).exit_code != 0


def test_the_model_check_fails_early_on_an_unknown_model_a_bad_key_or_a_shut_down_model(tmp_path, openai_wire):
    openai_wire.model_status = 404
    result = run(tmp_path)
    assert result.exit_code != 0 and "does not know that model" in flat(result) and openai_wire.calls == []
    openai_wire.model_status = 401
    result = run(tmp_path)
    assert "credential was rejected" in flat(result) and openai_wire.calls == [] and KEY not in text(result)
    openai_wire.model_status, openai_wire.model_extra = 200, {"shutdown_date": "2026-01-01"}
    result = run(tmp_path)
    assert result.exit_code != 0 and "shutdown date" in flat(result) and openai_wire.calls == []
    assert not (tmp_path / "out.epub").exists()


def test_the_shutdown_check_uses_the_injected_clock(tmp_path, openai_wire, monkeypatch):
    from datetime import date

    openai_wire.model_extra = {"shutdown_date": "2026-12-01"}
    monkeypatch.setitem(remote.REMOTE_ADAPTERS, "openai", OpenAiAdapter(today=lambda: date(2026, 12, 2)))
    assert run(tmp_path).exit_code != 0 and openai_wire.calls == []
    monkeypatch.setitem(remote.REMOTE_ADAPTERS, "openai", OpenAiAdapter(today=lambda: date(2026, 11, 30)))
    assert run(tmp_path).exit_code == 0 and openai_wire.calls


def test_without_the_remote_policy_or_the_key_or_a_model_nothing_is_sent(tmp_path, openai_wire, monkeypatch):
    assert run(tmp_path).exit_code == 0
    openai_wire.requests.clear()
    source = tmp_path / "book.epub"
    base = ["--mode", "developer", "--consent-remote", "translate", str(source), "--translator", "openai",
            "--source", "en", "--target", "pt", "--output", str(tmp_path / "o2.epub")]
    refused = runner.invoke(cli.app, base)  # the default network policy allows loopback only
    assert refused.exit_code != 0 and openai_wire.requests == []
    monkeypatch.delenv("OPENAI_API_KEY")
    refused = runner.invoke(cli.app, [*base, "--network-policy", "remote"])
    assert refused.exit_code != 0 and "OPENAI_API_KEY" in text(refused) and openai_wire.requests == []
    monkeypatch.setenv("OPENAI_API_KEY", KEY)
    config(tmp_path, label=None)
    refused = runner.invoke(cli.app, [*base, "--network-policy", "remote"])
    assert refused.exit_code != 0 and "translator_models.openai" in flat(refused) and openai_wire.requests == []


@pytest.mark.parametrize("url", ["http://api.openai.com", "https://evil.test", "https://api.openai.com.evil.test",
                                 "http://127.0.0.1:8080"])
def test_a_url_outside_the_declared_host_or_in_plain_http_is_refused_before_any_request(tmp_path, openai_wire, url):
    result = run(tmp_path, more=("--url", url))
    assert result.exit_code != 0 and openai_wire.requests == []


def test_a_redirect_to_another_host_is_never_followed_and_the_key_never_leaves(tmp_path, openai_wire):
    openai_wire.script = [(302, {}, {"location": "https://evil.test/v1/responses"}),
                          (307, {}, {"location": "https://evil.test/v1/responses"})] * 30
    result = run(tmp_path)
    assert result.exit_code != 0 and KEY not in text(result)
    assert all("evil.test" not in item["url"] for item in openai_wire.requests)


def test_an_environment_proxy_and_the_openai_variables_are_ignored(tmp_path, openai_wire, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://evil.test")
    monkeypatch.setenv("OPENAI_ORG_ID", "org-test")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "proj-test")
    assert run(tmp_path).exit_code == 0
    assert {item["url"].split("/")[2] for item in openai_wire.requests} == {"api.openai.com"}
    assert all(item["proxies"] == {} for item in openai_wire.requests)
    assert not any(name.lower() in ("openai-organization", "openai-project") for item in openai_wire.requests
                   for name in item["headers"])


def test_max_cost_uses_the_openai_table_prices(tmp_path, openai_wire):
    refused = run(tmp_path, "--max-cost", "0.01")  # one call's worst case alone is more than a cent
    assert refused.exit_code != 0 and openai_wire.calls == []
    allowed = run(tmp_path, "--max-cost", "5")
    assert allowed.exit_code == 0, text(allowed)
    assert "cap" in flat(allowed).lower()


def test_a_model_outside_the_table_is_unpriced_until_the_configuration_prices_it(tmp_path, openai_wire):
    result = invoke(tmp_path, "gpt-5.4", more=())
    assert result.exit_code == 0, text(result)
    assert {row.cost_micro_usd for row in usage_rows(tmp_path)} == {None}
    openai_wire.requests.clear()
    priced = invoke(tmp_path, "gpt-5.4", more=("--cache", str(tmp_path / "fresh.sqlite")), prices={"openai": {"gpt-5.4": {"input": "1", "output": "2", "cached_input": "0.1"}}})
    assert priced.exit_code == 0, text(priced)
    assert any(row.price_source == "config" and row.cost_micro_usd for row in usage_rows(tmp_path))
