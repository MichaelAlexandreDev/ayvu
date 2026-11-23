"""``benchmarks/run_eval.py``: one command for a list of ``provider:model`` pairs, in exactly one of three modes.

- ``--dry-run`` estimates tokens and cost per model on this machine and sends nothing;
- ``--fake`` rehearses the whole run with fake models and writes a report marked as fake;
- ``--real`` uses Ayvu's real adapters (``wiring.RealSource``) under Ayvu's network policy and consent.

Without one of them nothing runs. Every model and every judge is prepared before any segment is translated,
so a refusal (an unknown price under ``--max-cost``, a refused network policy, a missing key, no consent)
stops the run before any corpus text is sent. ``--score-blind FORM.csv`` scores a filled blind review form
and needs no mode.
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
from .blind import DEFAULT_PAIRS, DEFAULT_SEED, BlindError, key_path, render_score, score_blind
from .judge import checked_judges
from .report import RunInfo
from .reuse import ReuseError, git_history, load_earlier
from .runner import EXIT_REFUSED, Plan, dry_run, execute
from .sources import FakeSource, ModelSpec, SpecError

HARNESS_REVISION = 2
BENCHMARKS = Path(__file__).resolve().parents[1]
REPOSITORY = BENCHMARKS.parent
EXIT_USAGE = 2


def parser() -> argparse.ArgumentParser:
    parse = argparse.ArgumentParser(prog="run_eval.py", description="Evaluate translation providers on the corpus.")
    parse.add_argument("--models", nargs="+", metavar="PROVIDER:MODEL",
                       help="for example libretranslate:local ollama:qwen3:8b anthropic:claude-haiku-5-5")
    parse.add_argument("--judges", nargs="+", default=[], metavar="PROVIDER:MODEL",
                       help="MQM judges; each judges the models of the other providers")
    parse.add_argument("--reuse", action="append", default=[], type=Path, metavar="RESULTS.json",
                       help="reuse matching answers of an earlier run's results; repeat for each file")
    parse.add_argument("--segments", nargs="+", metavar="ID", help="run only these segments")
    parse.add_argument("--segment-timeout", type=float, metavar="SECONDS",
                       help="time limit of one segment; also each request's HTTP timeout")
    parse.add_argument("--batched", action="store_true", help="also translate the corpus in the core's batches")
    parse.add_argument("--blind-pairs", type=int, default=DEFAULT_PAIRS, help="pairs in the blind review form")
    parse.add_argument("--blind-seed", type=int, default=DEFAULT_SEED, help="seed of the blind review pairs")
    parse.add_argument("--score-blind", type=Path, metavar="FORM.csv", help="score a filled blind review form")
    parse.add_argument("--blind-key", type=Path, metavar="KEY.json", help="default: the form's -blind-key.json")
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


def _specs(values: list[str] | None) -> list[ModelSpec]:
    if not values:
        raise SpecError("--models is required: name at least one provider:model")
    specs = [ModelSpec.parse(value) for value in values]
    unknown = [spec.label for spec in specs if not wiring.known_provider(spec.provider)]
    if unknown:
        raise SpecError(f"unknown provider in {', '.join(unknown)}; use libretranslate, ollama, anthropic or openai")
    if len({spec.label for spec in specs}) != len(specs):
        raise SpecError("a model is listed twice")
    return specs


def _judges(values: list[str]) -> list[ModelSpec]:
    judges = checked_judges([ModelSpec.parse(value) for value in values])
    unknown = [spec.label for spec in judges if not wiring.known_provider(spec.provider)]
    if unknown:
        raise SpecError(f"unknown provider in judge {', '.join(unknown)}")
    return judges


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


def _plan(args) -> Plan:
    specs = _specs(args.models)
    judges = _judges(args.judges)
    if args.segment_timeout is not None and args.segment_timeout <= 0:
        raise SpecError("--segment-timeout must be a positive number of seconds")
    if args.blind_pairs < 0:
        raise SpecError("--blind-pairs cannot be negative")
    corpus = load_corpus(args.corpus)
    plan = Plan(specs, judges, corpus.select(args.segments), _cap(args.max_cost),
                _translator_settings(args.effort, specs + judges), batched=args.batched, timeout=args.segment_timeout,
                blind_pairs=args.blind_pairs, blind_seed=args.blind_seed)
    history = git_history(REPOSITORY)
    for path in args.reuse:
        models, note = load_earlier(path, history)
        plan.earlier += models
        if note:
            plan.notes.append(note)
    return plan


def _score(args, emit) -> int:
    key = args.blind_key or key_path(args.score_blind)
    try:
        emit(render_score(score_blind(args.score_blind, key)).rstrip("\n"))
    except (OSError, ValueError, KeyError) as error:
        emit(f"error: {error}" if isinstance(error, BlindError) else f"error: could not read {args.score_blind} or {key}")
        return EXIT_USAGE
    return 0


def _info(source, plan: Plan, args) -> RunInfo:
    return RunInfo(uuid4().hex[:8], datetime.now(UTC).isoformat(timespec="seconds"), source.mode, HARNESS_REVISION,
                   PRICE_TABLE_VERSION, plan.cap, args.network_policy or "loopback", _version(), _commit(),
                   None if not args.segments else tuple(segment.id for segment in plan.corpus.segments),
                   args.segment_timeout)


def main(argv: list[str] | None = None, *, emit: Callable[[str], None] = print,
         fake_source: Callable[[], object] = FakeSource) -> int:
    args = parser().parse_args(argv)
    if args.score_blind is not None:
        return _score(args, emit)
    try:
        plan = _plan(args)
    except (SpecError, CorpusError, ReuseError) as error:
        emit(f"error: {error}")
        return EXIT_USAGE
    if args.dry_run:
        emit(dry_run(plan))
        return 0
    if args.fake:
        source = fake_source()
        return execute(source, plan, _info(source, plan, args), args.out, emit)
    if not args.real:
        emit("error: choose --dry-run (estimate, sends nothing), --fake (rehearsal) or --real (calls the providers)")
        return EXIT_USAGE
    timeout = args.timeout if args.segment_timeout is None else args.segment_timeout
    with tempfile.TemporaryDirectory(prefix="ayvu-eval-") as workdir:
        source = wiring.RealSource(Path(workdir), plan.corpus, network_policy=args.network_policy,
                                   consented=frozenset(item.strip().lower() for item in args.consent_remote),
                                   libretranslate_url=args.libretranslate_url, ollama_url=args.ollama_url,
                                   timeout=timeout, retries=args.retries, translator_settings=plan.settings)
        return execute(source, plan, _info(source, plan, args), args.out, emit)


__all__ = ["EXIT_REFUSED", "EXIT_USAGE", "main", "parser"]


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
