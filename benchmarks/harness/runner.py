"""One evaluation, in the order that keeps the corpus on the machine until every check passed.

1. Every model and every judge is prepared (price, cap, network policy, key, consent, model check). One refusal
   stops the run here, with nothing of the corpus sent anywhere.
2. Each model translates the corpus segment by segment, taking from ``--reuse`` what an earlier run already
   translated under the same identity; with ``--batched``, it then translates the corpus again in batches.
3. Each judge reviews the translations of the models of other providers, the batched ones included.
4. The report is written, then the blind review form and its key.

A dry run does none of this: it estimates what steps 2 and 3 would send, and sends nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import wiring
from .batched import book_label, run_batched_scored
from .blind import DEFAULT_PAIRS, DEFAULT_SEED, draw_pairs, write_blind
from .corpus import Corpus
from .estimate import estimate_batched, estimate_judge, estimate_model, render_estimate
from .execution import ModelRun, run_model
from .judge import assign, glossary_hints, judge_model
from .mqm import segment_penalties
from .report import RunInfo, identity, report_stem, write_report
from .report_quality import Evaluation
from .reuse import EarlierModel, find, reuser
from .sources import HarnessRefusal, ModelSpec

EXIT_REFUSED = 1


@dataclass
class Plan:
    specs: list[ModelSpec]
    judges: list[ModelSpec]
    corpus: Corpus
    cap: int | None
    settings: dict
    earlier: list[EarlierModel] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    batched: bool = False
    timeout: float | None = None
    blind_pairs: int = DEFAULT_PAIRS
    blind_seed: int = DEFAULT_SEED


def _dry_identity(spec: ModelSpec, settings: dict) -> dict:
    run_settings = wiring.run_settings(spec, settings)
    return {"prompt_revision": None if run_settings is None else run_settings.prompt.revision,
            "prompt_digest": None if run_settings is None else run_settings.prompt.digest}


def would_reuse(plan: Plan, spec: ModelSpec) -> frozenset[str]:
    """The segments a run would take from ``--reuse``, by label, prompt, request and glossary (no server asked)."""
    current = _dry_identity(spec, plan.settings)
    return frozenset(segment.id for segment in plan.corpus.segments
                     if find(plan.earlier, spec.label, current, segment, plan.corpus, full=False) is not None)


def dry_run(plan: Plan) -> str:
    rows = [estimate_model(spec, plan.corpus, plan.settings, would_reuse(plan, spec)) for spec in plan.specs]
    if plan.batched:
        rows += [row for row in (estimate_batched(spec, plan.corpus, plan.settings) for spec in plan.specs) if row]
    assignment = assign(plan.specs, plan.judges)
    for judge in plan.judges:
        judged = [spec for spec in plan.specs if judge.label in assignment[spec.label]]
        if plan.batched:  # the batched translations of each LLM model are judged too
            judged += [spec for spec in judged if wiring.run_settings(spec, plan.settings) is not None]
        rows.append(estimate_judge(judge, judged, plan.corpus, plan.settings))
    note = None
    if plan.earlier or plan.notes:
        note = ("Reused segments are matched by model, prompt, request text and glossary; the run also checks the "
                "producer as served and the decoding settings, and sends any segment that differs.")
        note = "\n".join([note, *plan.notes])
    return render_estimate(rows, plan.corpus, plan.cap, reuse_note=note)


def _refused(refusal: HarnessRefusal, emit: Callable[[str], None]) -> int:
    emit(f"refused: {refusal.summary}")
    if refusal.next_step:
        emit(f"next step: {refusal.next_step}")
    if refusal.detail:
        emit(f"detail: {refusal.detail}")
    return EXIT_REFUSED


def _translate(prepared, plan: Plan, emit) -> tuple[list, list, list]:
    runs, batched, scored = [], [], []
    hints = glossary_hints(plan.corpus.glossary)
    for model in prepared:
        emit(f"running {model.spec.label} over {len(plan.corpus.segments)} segments")
        lookup = reuser(plan.earlier, model.spec.label, identity(ModelRun(model)), plan.corpus)
        runs.append(run_model(model, plan.corpus, reuse=lookup, timeout=plan.timeout, on_segment=lambda result: emit(
            f"  {result.segment_id}: {result.status}" + ("" if result.reused_from is None else " (reused)"))))
        if plan.batched:
            emit(f"running {model.spec.label} over the corpus in batches")
            measure, translations = run_batched_scored(model, plan.corpus, hints)
            batched.append(measure)
            if translations is not None:
                scored.append(translations)
    return runs, batched, scored


def _judge(judges, runs, scored, assignment, corpus, evaluation: Evaluation, emit) -> None:
    for judge in judges:
        for run in runs:
            if judge.spec.label in assignment[run.prepared.spec.label]:
                emit(f"judging {run.prepared.spec.label} with {judge.spec.label}")
                evaluation.judgements += judge_model(judge, run, corpus)
        for run in scored:
            label = run.prepared.spec.label
            if judge.spec.label in assignment[label]:
                emit(f"judging {book_label(label)} with {judge.spec.label}")
                for judgement in judge_model(judge, run, corpus):
                    judgement.model = book_label(label)
                    evaluation.judgements.append(judgement)


def execute(source, plan: Plan, info: RunInfo, out: Path, emit: Callable[[str], None]) -> int:
    prepared, judges = [], []
    try:
        for spec in plan.specs:
            prepared.append(source.prepare(spec, plan.corpus, max_cost_micro_usd=plan.cap))
            emit(f"prepared {spec.label}")
        for spec in plan.judges:
            judges.append(source.prepare_judge(spec, plan.corpus, max_cost_micro_usd=plan.cap))
            emit(f"prepared judge {spec.label}")
        runs, batched, scored = _translate(prepared, plan, emit)
        assignment = assign(plan.specs, plan.judges)
        assignment.update({book_label(run.prepared.spec.label): assignment[run.prepared.spec.label] for run in scored})
        evaluation = Evaluation(judges, [], assignment, batched, list(plan.notes))
        _judge(judges, runs, scored, assignment, plan.corpus, evaluation, emit)
    except HarnessRefusal as refusal:
        return _refused(refusal, emit)
    finally:
        for item in (*prepared, *judges):
            item.close()
    markdown, data = write_report(out, info, plan.corpus, runs, evaluation)
    emit(f"report: {markdown}")
    emit(f"results: {data}")
    pairs = draw_pairs(runs, plan.corpus, plan.blind_pairs, plan.blind_seed)
    if pairs:
        form, key = write_blind(out, report_stem(info), info.run_id, pairs, segment_penalties(evaluation.judgements),
                                plan.blind_seed)
        emit(f"blind review form ({len(pairs)} pairs, private): {form}")
        emit(f"blind review key (private): {key}")
    return 0
