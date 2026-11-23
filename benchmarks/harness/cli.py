"""``benchmarks/run_eval.py``: one command for a list of ``provider:model`` pairs, in exactly one of three modes.

- ``--dry-run`` estimates tokens and cost per model on this machine and sends nothing;
- ``--fake`` rehearses the whole run with fake models and writes a report marked as fake;
- ``--real`` uses Ayvu's real adapters (``wiring.RealSource``) under Ayvu's network policy and consent.

Without one of them nothing runs. Every model is prepared before any segment is translated, so a refusal
(an unknown price under ``--max-cost``, a refused network policy, a missing key, no consent) stops the
run before any corpus text is sent.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Callable
from uuid import uuid4

from ayvu.providers import PRICE_TABLE_VERSION, ProviderSetupError, micro_usd, validated_translator_settings

from . import wiring
from .corpus import CorpusError, load_corpus
from .estimate import estimate_model, render_estimate
from .execution import run_model
from .report import RunInfo, write_report
from .sources import FakeSource, HarnessRefusal, ModelSpec, SpecError

HARNESS_REVISION = 1
BENCHMARKS = Path(__file__).resolve().parents[1]
REPOSITORY = BENCHMARKS.parent
EXIT_REFUSED, EXIT_USAGE = 1, 2


def parser() -> argparse.ArgumentParser:
    parse = argparse.ArgumentParser(prog="run_eval.py", description="Evaluate translation providers on the corpus.")
    parse.add_argument("--models", nargs="+", required=True, metavar="PROVIDER:MODEL",
                       help="for example libretranslate:local ollama:qwen3:8b anthropic:claude-haiku-5-5")
    parse.add_argument("--corpus", type=Path, default=BENCHMARKS / "corpus")
    parse.add_argument("--out", type=Path, default=BENCHMARKS / "reports")
    mode = parse.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="estimate tokens and cost; send nothing")
    mode.add_argument("--fake", action="store_true", help="rehearse with fake models; contact no provider")
    mode.add_argument("--real", action="store_true", help="call the real providers")
    parse.add_argument("--max-cost", metavar="USD", help="cost cap of each model run, in US dollars")
    parse.add_argument("--network-policy", choices=("loopback", "remote", "none"), default=None,
                       help="Ayvu's network policy; a remote provider needs 'remote' (default: loopback)")
    parse.add_argument("--consent-remote", action="append", default=[], metavar="PROVIDER",
                       help="agree that the corpus goes to this remote provider; repeat for each one")
    parse.add_argument("--effort", default=None, help="reasoning effort of the remote models (default: Ayvu's)")
    parse.add_argument("--libretranslate-url", default=wiring.DEFAULT_LIBRETRANSLATE_URL)
    parse.add_argument("--ollama-url", default=None, help="default: Ollama's own address")
    parse.add_argument("--timeout", type=float, default=120.0, help="HTTP timeout per request, in seconds")
    parse.add_argument("--retries", type=int, default=1)
    return parse


def _specs(values: list[str]) -> list[ModelSpec]:
    specs = [ModelSpec.parse(value) for value in values]
    unknown = [spec.label for spec in specs if not wiring.known_provider(spec.provider)]
    if unknown:
        raise SpecError(f"unknown provider in {', '.join(unknown)}; use libretranslate, ollama, anthropic or openai")
    if len({spec.label for spec in specs}) != len(specs):
        raise SpecError("a model is listed twice")
    return specs


def _translator_settings(effort: str | None, specs: list[ModelSpec]) -> dict:
    if effort is None:
        return {}
    remote = sorted({spec.provider for spec in specs if wiring.is_remote(spec.provider)})
    try:
        return validated_translator_settings({provider: {"effort": effort} for provider in remote})
    except ProviderSetupError:
        raise SpecError("--effort must be one of low, medium, high, xhigh, max") from None


def _cap(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return micro_usd(value)
    except ProviderSetupError:
        raise SpecError("--max-cost must be a dollar amount, such as 0.50") from None


def _commit() -> str:
    try:
        done = subprocess.run(["git", "-C", str(REPOSITORY), "rev-parse", "--short=12", "HEAD"],
                              capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return done.stdout.strip() or "unknown"


def _version() -> str:
    try:
        return metadata.version("ayvu")
    except metadata.PackageNotFoundError:
        return "unknown"


def _run(source, specs, corpus, cap, args, emit) -> int:
    prepared = []
    try:
        for spec in specs:
            prepared.append(source.prepare(spec, corpus, max_cost_micro_usd=cap))
            emit(f"prepared {spec.label}")
        runs = []
        for model in prepared:
            emit(f"running {model.spec.label} over {len(corpus.segments)} segments")
            runs.append(run_model(model, corpus, on_segment=lambda result: emit(f"  {result.segment_id}: {result.status}")))
    except HarnessRefusal as refusal:
        emit(f"refused: {refusal.summary}")
        if refusal.next_step:
            emit(f"next step: {refusal.next_step}")
        if refusal.detail:
            emit(f"detail: {refusal.detail}")
        return EXIT_REFUSED
    finally:
        for model in prepared:
            model.close()
    info = RunInfo(uuid4().hex[:8], datetime.now(UTC).isoformat(timespec="seconds"), source.mode, HARNESS_REVISION,
                   PRICE_TABLE_VERSION, cap, args.network_policy or "loopback", _version(), _commit())
    markdown, data = write_report(args.out, info, corpus, runs)
    emit(f"report: {markdown}")
    emit(f"results: {data}")
    return 0


def main(argv: list[str] | None = None, *, emit: Callable[[str], None] = print,
         fake_source: Callable[[], object] = FakeSource) -> int:
    args = parser().parse_args(argv)
    try:
        specs = _specs(args.models)
        cap = _cap(args.max_cost)
        settings = _translator_settings(args.effort, specs)
        corpus = load_corpus(args.corpus)
    except (SpecError, CorpusError) as error:
        emit(f"error: {error}")
        return EXIT_USAGE
    if args.dry_run:
        emit(render_estimate([estimate_model(spec, corpus, settings) for spec in specs], corpus, cap))
        return 0
    if args.fake:
        return _run(fake_source(), specs, corpus, cap, args, emit)
    if not args.real:
        emit("error: choose --dry-run (estimate, sends nothing), --fake (rehearsal) or --real (calls the providers)")
        return EXIT_USAGE
    with tempfile.TemporaryDirectory(prefix="ayvu-eval-") as workdir:
        source = wiring.RealSource(Path(workdir), corpus, network_policy=args.network_policy,
                                   consented=frozenset(item.strip().lower() for item in args.consent_remote),
                                   libretranslate_url=args.libretranslate_url, ollama_url=args.ollama_url,
                                   timeout=args.timeout, retries=args.retries, translator_settings=settings)
        return _run(source, specs, corpus, cap, args, emit)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
