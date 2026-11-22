"""`ayvu ai-review` with a remote reviewer (#384): the network policy, the project's consent and the cost cap.

The fake remote adapter and the instrumented wire of #379 stand in for the provider; the production
composition, consent store, LLM core and ``network.remote_http`` all run. Every refusal sends nothing.
"""
from __future__ import annotations

import json

import pytest

from ayvu.interfaces.cli.app import app
from ayvu.jobs.model import JobState
from ayvu.projects.schema import open_remote_consents
from ayvu.projects.store import ProjectJsonRepository
from ayvu.review import decode_review_package
from tests.support.ai_review_fakes import remote_review_answer
from tests.support.cli_rich_runtime_support import labeled_runtime, text  # noqa: F401
from tests.support.cli_translate_project_support import _book, _isolated_from_the_user, _jobs, _run, runner  # noqa: F401
from tests.support.remote_fakes import HOST, MODEL, RETENTION, SECRET, fake_remote, wire  # noqa: F401


@pytest.fixture
def translated(tmp_path):
    source = _book(tmp_path / "book.epub")
    package = tmp_path / "review.csv"
    with pytest.MonkeyPatch.context() as translation:
        result, _ = _run(tmp_path, translation, "--review-output", str(package), source=source,
                         output=tmp_path / "machine.epub")
    assert result.exit_code == 0, result.output
    return source, package


def review(tmp_path, source, package, *root, more=(), mode="developer", stdin=None):
    return runner.invoke(app, ["--mode", mode, *root, "ai-review", str(source), str(package), "--reviewer",
                               f"fake_remote:{MODEL}", "--cache", str(tmp_path / "cache.sqlite"), *more], input=stdin)


def consents(tmp_path):
    repository = ProjectJsonRepository(tmp_path / "processing")
    found = []
    for project in repository.list_projects():
        paths = repository.resolve_database_paths(project.project_id)
        found.extend(open_remote_consents(paths.database, paths.backups, project.project_id).list())
    return found


def review_jobs(tmp_path):
    return [job for job in _jobs(tmp_path) if job.request.command_type == "ai_review_package"]


def test_a_remote_reviewer_under_the_loopback_policy_is_refused_before_any_text_is_sent(tmp_path, translated, fake_remote,
                                                                                       wire):
    source, package = translated
    refused = review(tmp_path, source, package, "--consent-remote")
    assert refused.exit_code == 1, text(refused)
    assert "--network-policy remote" in " ".join(text(refused).split())
    assert wire.requests == [] and consents(tmp_path) == [] and review_jobs(tmp_path) == []


def test_a_remote_reviewer_without_consent_is_refused_and_nothing_falls_back(tmp_path, translated, fake_remote, wire):
    source, package = translated
    refused = review(tmp_path, source, package, "--network-policy", "remote")
    assert refused.exit_code == 1, text(refused)
    assert "needs your consent. Nothing was sent." in text(refused) and "--consent-remote" in text(refused)
    assert wire.requests == [] and consents(tmp_path) == [] and review_jobs(tmp_path) == []
    assert not (tmp_path / "review-ai-review.csv").exists()


def test_common_mode_asks_in_plain_words_and_names_the_machine_translation(tmp_path, translated, fake_remote, wire):
    source, package = translated
    refused = review(tmp_path, source, package, "--network-policy", "remote", mode="common", stdin="n\n")
    output = " ".join(text(refused).split())
    assert refused.exit_code == 1 and "its machine translation" in output and RETENTION in output
    assert wire.requests == []


def test_the_consent_flag_records_the_projects_consent_and_the_review_goes_over_https(tmp_path, translated,
                                                                                     fake_remote, wire):
    source, package = translated
    wire.answer = remote_review_answer
    result = review(tmp_path, source, package, "--network-policy", "remote", "--consent-remote")
    assert result.exit_code == 0, text(result)
    [consent] = consents(tmp_path)
    assert (consent.provider, consent.text_version) == ("fake_remote", "remote-egress-v1")
    assert {item["url"] for item in wire.requests} == {f"https://{HOST}/v1/translate"}
    assert all(item["headers"]["Authorization"] == f"Bearer {SECRET}" for item in wire.requests)
    sent = [json.loads(item["body"]["user"]) for item in wire.requests]
    assert all(SECRET not in json.dumps(item) for item in sent)
    rows = decode_review_package((tmp_path / "review-ai-review.csv").read_bytes()).rows
    assert any(row.ai_finding == "mistranslation" for row in rows)
    # The same consent admits the next review: developer mode without the flag is not asked again.
    again = review(tmp_path, source, package, "--network-policy", "remote", more=("--overwrite",))
    assert again.exit_code == 0, text(again)


def test_the_reviewers_own_cost_cap_stops_the_review_and_writes_nothing(tmp_path, translated, fake_remote, wire):
    source, package = translated
    config = tmp_path / "config" / "ayvu" / "config.json"
    data = json.loads(config.read_text())
    data["prices"] = {"fake_remote": {MODEL: {"input": "1000", "output": "1000"}}}
    config.write_text(json.dumps(data))
    machine = (tmp_path / "machine.epub").read_bytes()
    stopped = review(tmp_path, source, package, "--network-policy", "remote", "--consent-remote",
                     "--max-cost", "0.01")
    assert stopped.exit_code == 1, text(stopped)
    assert "stopped at its cost cap. Nothing was written." in text(stopped)
    assert "of the $0.01 cap (--max-cost)" in " ".join(text(stopped).split())
    assert wire.requests == [] and not (tmp_path / "review-ai-review.csv").exists()
    assert (tmp_path / "machine.epub").read_bytes() == machine
    [job] = review_jobs(tmp_path)
    assert job.state is JobState.FAILED and job.terminal_summary.reason_code == "cost_budget_reached"


def test_a_cap_without_a_known_price_is_refused_before_anything_is_sent(tmp_path, translated, fake_remote, wire):
    source, package = translated
    refused = review(tmp_path, source, package, "--network-policy", "remote", "--consent-remote", "--max-cost", "1")
    assert refused.exit_code == 1 and "price_unknown" in text(refused)
    assert wire.requests == [] and consents(tmp_path) == []
