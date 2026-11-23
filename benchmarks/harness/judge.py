"""The MQM judges: Ayvu's own LLM review (#384) of each model's translations, by a model of another provider.

A judge is an ``ayvu.providers.llm.LlmReviewer`` prepared exactly as ``ayvu ai-review`` prepares its reviewer:
the same preflight as a translation with that model (network policy, credential, egress consent, model check),
the review prompt and strict schema of AI-10, the model's batch policy and decoding settings, and its own meter
with its own ``--max-cost`` cap (``operation = review``). No new prompt or HTTP client is written here.

- **Cross-provider.** A judge never judges a model of its own provider: an Anthropic model is judged by the
  OpenAI judge and the other way round; LibreTranslate and Ollama are judged by every judge, and averaged.
- **Blind.** The judge sees the source, the translation and the glossary rules found in them, under prompt ids
  (``r0``, ``r1`` ...); never the model, the provider or the segment id.
- The target language is the one the translators were asked for (``pt``), so a judge does not penalise a
  model for a variant it was not asked to write; the European Portuguese check (``ptpt.py``) reports that.
"""
from __future__ import annotations

from dataclasses import asdict

from ayvu.providers import cost_micro_usd
from ayvu.providers.llm import GlossaryHint, GlossaryRule, ReviewItem

from .corpus import Corpus
from .execution import ModelRun
from .metrics import TRANSLATED
from .mqm import Judgement
from .sources import LIBRETRANSLATE, ModelSpec, PreparedJudge, SpecError

COST_BUDGET_REACHED = "cost_budget_reached"


def checked_judges(judges: list[ModelSpec]) -> list[ModelSpec]:
    """A judge is an LLM, named once. LibreTranslate translates but cannot review, as in ``ai-review``."""
    if any(spec.provider == LIBRETRANSLATE for spec in judges):
        raise SpecError("LibreTranslate cannot judge; a judge is an LLM (ollama or a remote provider)")
    if len({spec.label for spec in judges}) != len(judges):
        raise SpecError("a judge is listed twice")
    return judges


def assign(models: list[ModelSpec], judges: list[ModelSpec]) -> dict[str, tuple[str, ...]]:
    """Model label -> the judges of every other provider; a model is never judged by its own provider."""
    return {model.label: tuple(judge.label for judge in judges if judge.provider != model.provider) for model in models}


def glossary_hints(glossary) -> tuple[GlossaryHint, ...]:
    """The corpus glossary as the LLM core's hints, in the glossary's order, as composition gives them."""
    return tuple(GlossaryHint(GlossaryRule(entry.rule), entry.term,
                              entry.translation if entry.rule == GlossaryRule.TRANSLATE else None)
                 for entry in glossary.entries)


def item_hints(hints: tuple[GlossaryHint, ...], source: str, translation: str) -> tuple[GlossaryHint, ...]:
    """The rules whose term occurs in the source or the translation, as the AI review selects them."""
    haystack = f"{source}\n{translation}".casefold()
    return tuple(hint for hint in hints if hint.term.casefold() in haystack)


def review_items(run: ModelRun, corpus: Corpus) -> tuple[ReviewItem, ...]:
    """One item per translated segment: its visible source and the model's final visible text. Nothing else."""
    hints = glossary_hints(corpus.glossary)
    by_id = {segment.id: segment for segment in corpus.segments}
    items = []
    for result in run.results:
        if result.status != TRANSLATED or not (result.output_text or "").strip():
            continue
        source = by_id[result.segment_id].source_text
        items.append(ReviewItem(result.segment_id, source, result.output_text,
                                item_hints(hints, source, result.output_text)))
    return tuple(items)


def _cost(judge: PreparedJudge, usage) -> int | None:
    price = None if judge.price is None else judge.price.price
    return cost_micro_usd(price, usage.input_tokens, usage.output_tokens, usage.cached_input_tokens or 0)


def judge_model(judge: PreparedJudge, run: ModelRun, corpus: Corpus) -> list[Judgement]:
    """The judge's review of one model's translations, through ``LlmReviewer.review``."""
    items = review_items(run, corpus)
    if not items:
        return []
    by_id = {segment.id: segment for segment in corpus.segments}
    results = judge.reviewer.review(items, corpus.source, corpus.target)
    judgements = []
    for result in results:
        segment = by_id[result.item_id]
        judgement = Judgement(judge.spec.label, run.prepared.spec.label, segment.id, segment.kind, segment.words,
                              input_tokens=result.usage.input_tokens, output_tokens=result.usage.output_tokens,
                              cost_micro_usd=_cost(judge, result.usage))
        if result.answer is None:
            judgement.failure = result.failure.code if result.failure is not None else "review_failed"
            judge.stopped_at_cap = judge.stopped_at_cap or judgement.failure == COST_BUDGET_REACHED
        else:
            judgement.finding, judgement.severity = result.answer.finding, result.answer.severity
            judgement.reason = result.answer.reason
        judgements.append(judgement)
    return judgements


def judge_identity(judge: PreparedJudge) -> dict:
    """What judged, as the provider served it, with the review prompt and price it ran with."""
    price, semantics = judge.price, judge.settings.semantics()
    return {
        "spec": judge.spec.label, "producer": asdict(judge.producer),
        "prompt_revision": judge.settings.prompt.revision, "prompt_digest": judge.settings.prompt.digest,
        "prompt_strategy": semantics.prompt_strategy,
        "generation_parameters": [[key, kind, value] for key, kind, value in semantics.generation_parameters],
        "price": None if price is None else {"version": price.version, "source": price.source.value,
                                             "input": str(price.price.input), "output": str(price.price.output)},
        "max_cost_micro_usd": judge.meter.max_cost_micro_usd, "network_policy": judge.network_policy,
        "consent": judge.consent, "stopped_at_cost_cap": judge.stopped_at_cap, "notes": list(judge.notes),
    }
