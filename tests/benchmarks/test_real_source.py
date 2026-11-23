"""``--real`` through Ayvu's composition, over fake transports only: the fake remote adapter behind an
instrumented ``HTTPAdapter.send`` and a fake Ollama server on a loopback socket (``tests/support``).

A remote provider without consent, or without the ``remote`` network policy, is refused with zero requests;
with both, the corpus goes only to the adapter's declared host and the report records the consent.
"""
from __future__ import annotations

import ast
import json
import re

import pytest
import requests
from requests.adapters import HTTPAdapter

from benchmarks.harness import cli
from tests.benchmarks.bench_support import isolated, run  # noqa: F401
from tests.support.ollama_fakes import DIGEST_A, MODEL as OLLAMA_MODEL, fake_ollama  # noqa: F401
from tests.support.paths import PROJECT_ROOT
from tests.support.remote_fakes import HOST, MODEL, SECRET, fake_remote, wire  # noqa: F401

REMOTE = f"fake_remote:{MODEL}"


def test_a_remote_provider_without_consent_is_refused_before_anything_is_sent(isolated, fake_remote, wire):
    outcome = run(isolated, "--real", "--network-policy", "remote", "--models", REMOTE)
    assert outcome.code == cli.EXIT_REFUSED
    assert "Remote translation needs your consent. Nothing was sent." in outcome.text
    assert "--consent-remote fake_remote" in outcome.text and "detail: remote_consent_refused" in outcome.text
    assert wire.requests == [] and outcome.reports() == []


def test_consent_to_another_provider_is_not_consent(isolated, fake_remote, wire):
    outcome = run(isolated, "--real", "--network-policy", "remote", "--consent-remote", "openai", "--models", REMOTE)
    assert outcome.code == cli.EXIT_REFUSED and wire.requests == []


def test_a_remote_provider_needs_the_remote_network_policy(isolated, fake_remote, wire):
    outcome = run(isolated, "--real", "--consent-remote", "fake_remote", "--models", REMOTE)
    assert outcome.code == cli.EXIT_REFUSED and "refused:" in outcome.text
    assert wire.requests == [] and outcome.reports() == []


def test_a_refused_model_stops_the_run_before_any_other_model_translates(isolated, fake_remote, wire, fake_ollama):
    outcome = run(isolated, "--real", "--network-policy", "remote", "--ollama-url", fake_ollama.url,
                  "--models", f"ollama:{OLLAMA_MODEL}", REMOTE)
    assert outcome.code == cli.EXIT_REFUSED
    # The wire stands in for every HTTP send here, Ollama's too: only Ollama's model discovery went out.
    assert [item["url"].rsplit("/", 2)[-2:] for item in wire.requests] == [["api", "tags"]]
    assert fake_ollama.chat_count() == 0 and outcome.reports() == []


def test_with_consent_the_corpus_goes_only_to_the_declared_host(isolated, fake_remote, wire):
    outcome = run(isolated, "--real", "--network-policy", "remote", "--consent-remote", "fake_remote",
                  "--models", REMOTE)
    assert outcome.code == 0, outcome.text
    assert wire.requests and {item["url"] for item in wire.requests} == {f"https://{HOST}/v1/translate"}
    [model] = outcome.data()["models"]
    assert model["identity"]["producer"]["model"] == f"declared:{MODEL}"
    assert model["identity"]["consent"]["text_version"] == "remote-egress-v1"
    assert model["identity"]["prompt_revision"] == 3 and model["identity"]["price"] is None  # v3 since #419
    assert model["summary"]["translated"] == 36 and model["summary"]["cost_micro_usd"] is None
    for path in outcome.reports():
        assert SECRET not in path.read_text(encoding="utf-8")


def test_ollama_runs_through_its_real_adapter_and_records_the_served_digest(isolated, fake_ollama):
    outcome = run(isolated, "--real", "--ollama-url", fake_ollama.url, "--models", f"ollama:{OLLAMA_MODEL}")
    assert outcome.code == 0, outcome.text
    [model] = outcome.data()["models"]
    assert model["identity"]["producer"]["model"] == f"{OLLAMA_MODEL}@{DIGEST_A}"
    assert model["summary"]["translated"] == 36 and model["summary"]["cost_micro_usd"] == 0
    assert fake_ollama.chat_count() == 36


class LibreTranslateWire:
    """``HTTPAdapter.send`` for a LibreTranslate server: en and pt, and a translation that drops every protected
    placeholder after the first, as a weak machine translator does, and otherwise echoes the text."""

    def __init__(self):
        self.requests = []

    def __call__(self, adapter, request, **kwargs):
        self.requests.append(request.url)
        if request.url.endswith("/languages"):
            payload = [{"code": "en", "name": "English", "targets": ["pt"]},
                       {"code": "pt", "name": "Portuguese", "targets": ["en"]}]
        else:
            text = json.loads(request.body)["q"]
            payload = {"translatedText": re.sub(r"__AYVU_PROTECTED_[1-9]\d*__", "", text)}
        response = requests.Response()
        response.status_code, response.url, response.request = 200, request.url, request
        response._content = json.dumps(payload).encode()
        return response


@pytest.fixture
def libretranslate(monkeypatch):
    wire = LibreTranslateWire()
    monkeypatch.setattr(HTTPAdapter, "send", lambda adapter, request, **kwargs: wire(adapter, request, **kwargs))
    return wire


def test_libretranslate_runs_through_its_preflight_and_its_broken_placeholders_fail_the_strict_check(
        isolated, libretranslate):
    outcome = run(isolated, "--real", "--libretranslate-url", "http://localhost:5000", "--models",
                  "libretranslate:local-test")
    assert outcome.code == 0, outcome.text
    assert libretranslate.requests[0] == "http://localhost:5000/languages"
    assert {url for url in libretranslate.requests[1:]} == {"http://localhost:5000/translate"}
    [model] = outcome.data()["models"]
    assert model["identity"]["producer"]["model"] == "declared:local-test"
    assert model["identity"]["prompt_revision"] is None and model["summary"]["cost_micro_usd"] == 0
    segments = {item["segment_id"]: item for item in model["segments"]}
    # One protected part survives the first answer; two do not, and Ayvu's stages recover around them.
    assert segments["tec-02"]["strict_pass"] is False and segments["tec-02"]["recovered"] is True
    assert segments["tec-02"]["status"] == "translated" and "translator_models.ollama" in segments["tec-02"]["output_text"]
    assert segments["lit-01"]["strict_pass"] is True and segments["lit-01"]["calls"] == 1
    assert model["summary"]["strict_passed"] < model["summary"]["strict_attempted"] == 36


def test_an_invalid_libretranslate_label_is_refused_before_the_server_is_asked(isolated, libretranslate):
    outcome = run(isolated, "--real", "--models", "libretranslate:Not A Label")
    assert outcome.code == cli.EXIT_REFUSED and "detail: invalid_model_name" in outcome.text
    assert libretranslate.requests == [] and outcome.reports() == []


def test_only_the_wiring_module_imports_ayvus_composition():
    harness = PROJECT_ROOT / "benchmarks" / "harness"
    importers = set()
    for path in harness.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("ayvu.composition"):
                importers.add(path.name)
    assert importers == {"wiring.py"}
