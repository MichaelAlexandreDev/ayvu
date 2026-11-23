"""The dry run: tokens and cost of the translations, the per-book pass and the judges, with nothing sent anywhere.

A model translator's estimate is Ayvu's own dry-run estimator (#380), over the exact request texts a run
sends (special terms already protected) and with the model's run settings; LibreTranslate is billed by
nothing and is counted in characters. A segment ``--reuse`` would take from an earlier run is not counted.
The per-book pass (``--batched``) is the core's batches of the whole corpus, rendered and estimated as the
core renders them. A judge's estimate is Ayvu's ``LlmReviewEstimator``, as ``ai-review --dry-run`` makes it,
over every segment of every model it would judge; the translation is not known yet, so the source stands in
for it. A price comes from the dated table; an unknown price is unknown, never zero.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from ayvu.providers import cost_micro_usd, resolve_price
from ayvu.providers.llm import LlmReviewEstimator, LlmReviewSettings, PromptSegment, ReviewItem, estimate_call, render_prompt

from . import wiring
from .batched import planned_batches
from .corpus import Corpus
from .judge import glossary_hints, item_hints
from .metrics import sum_known, usd
from .sources import LIBRETRANSLATE, ModelSpec


@dataclass(frozen=True)
class EstimateRow:
    spec: ModelSpec
    calls: int
    characters: int
    input_tokens: int | None
    output_tokens: int | None
    worst_output_tokens: int | None
    cost_micro_usd: int | None
    worst_cost_micro_usd: int | None
    price_version: str | None
    approximate: bool
    reused: int = 0
    role: str = "translation"  # or "per-book" or "judge"


def estimate_model(spec: ModelSpec, corpus: Corpus, translator_settings: dict | None,
                   reused: frozenset[str] = frozenset()) -> EstimateRow:
    sent = replace(corpus, segments=tuple(segment for segment in corpus.segments if segment.id not in reused))
    skipped = len(corpus.segments) - len(sent.segments)
    if spec.provider == LIBRETRANSLATE:
        price = resolve_price(spec.provider, spec.model)
        characters = sum(len(segment.request_text) for segment in sent.segments)
        return EstimateRow(spec, len(sent.segments), characters, None, None, None, 0, 0,
                           None if price is None else price.version, False, skipped)
    summary = wiring.dry_run_estimate(spec, sent, translator_settings)
    return EstimateRow(spec, summary.calls, summary.characters, summary.input_tokens, summary.output_tokens,
                       summary.worst_output_tokens, summary.cost_micro_usd, summary.worst_cost_micro_usd,
                       summary.price_version, summary.approximate, skipped)


def _priced(spec: ModelSpec, role: str, calls: int, characters: int, inputs: int, outputs: int, worst: int) -> EstimateRow:
    resolved = resolve_price(spec.provider, spec.model)
    price = None if resolved is None else resolved.price
    return EstimateRow(spec, calls, characters, inputs, outputs, worst, cost_micro_usd(price, inputs, outputs),
                       cost_micro_usd(price, inputs, worst), None if resolved is None else resolved.version, True,
                       role=role)


def estimate_batched(spec: ModelSpec, corpus: Corpus, translator_settings: dict | None) -> EstimateRow | None:
    """The per-book pass of one LLM model; None for LibreTranslate, which has no batch."""
    settings = wiring.run_settings(spec, translator_settings)
    if settings is None:
        return None
    hints = glossary_hints(corpus.glossary)
    texts = [segment.request_text for segment in corpus.segments]
    inputs = outputs = worst = 0
    groups = planned_batches(texts, settings, corpus.source, corpus.target, hints)
    for group in groups:
        segments = tuple(PromptSegment(f"s{index}", texts[index]) for index in group)
        request = render_prompt(settings.prompt, corpus.source, corpus.target, segments, settings.decoding, hints)
        call = estimate_call(request, segments, settings.batch)
        inputs, outputs, worst = inputs + call.input_tokens, outputs + call.output_tokens, worst + call.worst_output_tokens
    return _priced(spec, "per-book", len(groups), sum(map(len, texts)), inputs, outputs, worst)


def estimate_judge(judge: ModelSpec, models: list[ModelSpec], corpus: Corpus, translator_settings: dict | None) -> EstimateRow:
    """Every segment of every model this judge would judge, with the source standing in for the translation."""
    settings = LlmReviewSettings.from_translation(wiring.run_settings(judge, translator_settings))
    estimator = LlmReviewEstimator(settings, corpus.source, corpus.target)
    hints = glossary_hints(corpus.glossary)
    for _model in models:
        estimator.add(tuple(ReviewItem(segment.id, segment.source_text, segment.source_text,
                                       item_hints(hints, segment.source_text, segment.source_text))
                            for segment in corpus.segments))
    return _priced(judge, "judge", estimator.calls, estimator.characters, estimator.input_tokens,
                   estimator.output_tokens, estimator.worst_output_tokens)


def _count(value: int | None) -> str:
    return "n/a" if value is None else str(value)


def _table(rows: list[EstimateRow], reuse_column: bool) -> list[str]:
    extra = " Reused |" if reuse_column else ""
    lines = [f"| Model | Calls |{extra} Characters | Input tokens | Output tokens | Cost US$ | Worst case US$ | Price table |",
             "| --- | --- |" + (" --- |" if reuse_column else "") + " --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        approximate = " (approx.)" if row.approximate else ""
        reused = f" {row.reused} |" if reuse_column else ""
        lines.append(f"| `{row.spec.label}` | {row.calls} |{reused} {row.characters} | {_count(row.input_tokens)}{approximate} "
                     f"| {_count(row.output_tokens)} | {usd(row.cost_micro_usd)} | {usd(row.worst_cost_micro_usd)} "
                     f"| {row.price_version or 'unknown'} |")
    return lines


def render_estimate(rows: list[EstimateRow], corpus: Corpus, max_cost_micro_usd: int | None, *,
                    reuse_note: str | None = None) -> str:
    translation = [row for row in rows if row.role == "translation"]
    lines = [f"Dry run: {corpus.corpus_id}, {len(corpus.segments)} segments, nothing was sent.", "",
             *_table(translation, reuse_note is not None)]
    for role, title in (("per-book", "Per-book pass (--batched), the whole corpus in the core's batches:"),
                        ("judge", "MQM judges (Ayvu's LLM review), every segment of every model each one judges:")):
        chosen = [row for row in rows if row.role == role]
        if chosen:
            lines += ["", title, "", *_table(chosen, False)]
    total = sum_known([row.cost_micro_usd for row in rows])
    worst = sum_known([row.worst_cost_micro_usd for row in rows])
    lines += ["", f"Total estimated cost: US$ {usd(total)} (worst case US$ {usd(worst)}, the full output allowance "
                  "of every call, which is what a cost cap reserves)."]
    if reuse_note:
        lines.append(reuse_note)
    if max_cost_micro_usd is not None:
        lines.append(f"Cost cap: US$ {usd(max_cost_micro_usd)} per model run and per judge.")
    unknown = sorted({row.spec.label for row in rows if row.cost_micro_usd is None})
    if unknown:
        lines.append(f"No price is known for {', '.join(unknown)}: its cost is unknown, never zero.")
    return "\n".join(lines) + "\n"
