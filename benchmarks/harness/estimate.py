"""The dry run: tokens and cost per model, estimated on this machine, with nothing sent anywhere.

A model translator's estimate is Ayvu's own dry-run estimator (#380), over the exact request texts a run
sends (special terms already protected) and with the model's run settings; LibreTranslate is billed by
nothing and is counted in characters. A price comes from the dated table; an unknown price is unknown.
"""
from __future__ import annotations

from dataclasses import dataclass

from ayvu.providers import resolve_price

from . import wiring
from .corpus import Corpus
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


def estimate_model(spec: ModelSpec, corpus: Corpus, translator_settings: dict | None) -> EstimateRow:
    if spec.provider == LIBRETRANSLATE:
        price = resolve_price(spec.provider, spec.model)
        characters = sum(len(segment.request_text) for segment in corpus.segments)
        return EstimateRow(spec, len(corpus.segments), characters, None, None, None, 0, 0,
                           None if price is None else price.version, False)
    summary = wiring.dry_run_estimate(spec, corpus, translator_settings)
    return EstimateRow(spec, summary.calls, summary.characters, summary.input_tokens, summary.output_tokens,
                       summary.worst_output_tokens, summary.cost_micro_usd, summary.worst_cost_micro_usd,
                       summary.price_version, summary.approximate)


def _count(value: int | None) -> str:
    return "n/a" if value is None else str(value)


def render_estimate(rows: list[EstimateRow], corpus: Corpus, max_cost_micro_usd: int | None) -> str:
    lines = [f"Dry run: {corpus.corpus_id}, {len(corpus.segments)} segments, nothing was sent.", "",
             "| Model | Calls | Characters | Input tokens | Output tokens | Cost US$ | Worst case US$ | Price table |",
             "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        approximate = " (approx.)" if row.approximate else ""
        lines.append(f"| `{row.spec.label}` | {row.calls} | {row.characters} | {_count(row.input_tokens)}{approximate} "
                     f"| {_count(row.output_tokens)} | {usd(row.cost_micro_usd)} | {usd(row.worst_cost_micro_usd)} "
                     f"| {row.price_version or 'unknown'} |")
    total = sum_known([row.cost_micro_usd for row in rows])
    worst = sum_known([row.worst_cost_micro_usd for row in rows])
    lines += ["", f"Total estimated cost: US$ {usd(total)} (worst case US$ {usd(worst)}, the full output allowance "
                  "of every call, which is what a cost cap reserves)."]
    if max_cost_micro_usd is not None:
        lines.append(f"Cost cap: US$ {usd(max_cost_micro_usd)} per model run.")
    unknown = [row.spec.label for row in rows if row.cost_micro_usd is None]
    if unknown:
        lines.append(f"No price is known for {', '.join(unknown)}: its cost is unknown, never zero.")
    return "\n".join(lines) + "\n"
