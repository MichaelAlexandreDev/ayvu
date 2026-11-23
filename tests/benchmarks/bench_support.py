"""Shared helpers of the evaluation harness tests (#378). No real provider and no network is ever used.

HOME, XDG_CONFIG_HOME and the working directory are isolated, as for CLI tests, although the harness
reads no configuration. Real-mode tests drive Ayvu's composition over the fake transports in
``tests/support`` (an instrumented ``HTTPAdapter.send`` or a fake server on a loopback socket).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tests.support.paths import PROJECT_ROOT

CORPUS = PROJECT_ROOT / "benchmarks" / "corpus"


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


@dataclass
class Outcome:
    code: int
    lines: list[str] = field(default_factory=list)
    out: Path | None = None

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def reports(self) -> list[Path]:
        return sorted(self.out.glob("*")) if self.out is not None and self.out.exists() else []

    def data(self) -> dict:
        [path] = [item for item in self.reports() if item.suffix == ".json" and not item.name.endswith("-blind-key.json")]
        return json.loads(path.read_text(encoding="utf-8"))


def run(tmp_path: Path, *arguments: str, corpus: Path = CORPUS, **options) -> Outcome:
    from benchmarks.harness import cli

    out = tmp_path / "reports"
    outcome = Outcome(0, out=out)
    outcome.code = cli.main(["--corpus", str(corpus), "--out", str(out), *arguments], emit=outcome.lines.append,
                            **options)
    return outcome


def write_corpus(directory: Path, segments: list[dict], terms: dict | None = None) -> Path:
    """A small corpus in the shipped corpus's format."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "terms.json").write_text(json.dumps(terms or {}), encoding="utf-8")
    manifest = {"corpus_id": "test-corpus", "source_language": "en", "target_language": "pt",
                "target_variant": "pt-BR", "glossary": "terms.json", "segments": segments}
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory


def authored(segment_id: str, html: str, kind: str = "prose", **more) -> dict:
    return {"id": segment_id, "kind": kind, "licence": "project-authored", "html": html, **more}


class Forbidden:
    """Fails the test the moment it is constructed or called: a real path that must stay untouched."""

    def __init__(self, *args, **kwargs):
        raise AssertionError("a real provider source was built")


def model_run(spec: str, results: list, *, price=None, settings=None):
    """A finished model run over fixed results, with a dummy provider that must never be called."""
    from ayvu.provenance import ProducerIdentity
    from ayvu.translation import RunMeter
    from benchmarks.harness.execution import ModelRun
    from benchmarks.harness.sources import ModelSpec, PreparedModel

    parsed = ModelSpec.parse(spec)
    producer = ProducerIdentity(parsed.provider, "declared:test-model", "test@1", "llm_core@1")
    prepared = PreparedModel(parsed, Forbidden, producer, settings, price, RunMeter(parsed.provider, parsed.model, price))
    return ModelRun(prepared, list(results))


def fake_judge(spec: str, judge=None, *, cap: int | None = None):
    """A judge prepared by the fake source: Ayvu's real reviewer over a ``FakeJudgeModel``."""
    from benchmarks.harness.sources import FakeSource, ModelSpec, no_finding

    source = FakeSource(judge=judge or no_finding)
    prepared = source.prepare_judge(ModelSpec.parse(spec), None, max_cost_micro_usd=cap)
    return prepared, source.judges[0]
