"""``--batched``: the per-book measure. A model translates the whole corpus in batches, as one book's document.

Every segment's request (its template with special terms protected, the very text the per-segment pass sends)
goes to the LLM core's own ``LlmTranslationProvider.execute_batch``, which groups units with the model's batch
policy (``plan_batches``: up to ``batch_max_units`` units and ``batch_token_budget`` estimated tokens per
request), checks each answer strictly, and retries a broken batch unit by unit. The prompt's instructions and
the glossary are then paid once per batch instead of once per segment.

Ayvu's book pipeline sends one unit per request today (``LlmUsageEstimator``'s rule), so this pass measures what
the core's batching costs, next to the per-segment default; it is not what ``ayvu translate`` sends yet.

LibreTranslate has no batch here: it is billed by nothing and is reported as not applicable. The pass shares the
model's meter, so ``--max-cost`` caps both passes of a model together.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable
from uuid import uuid4

from ayvu.providers import ProviderStatus, TranslationProviderRequest, cost_micro_usd
from ayvu.providers.llm import PromptSegment, estimate_tokens, plan_batches, render_prompt

from .corpus import Corpus
from .metrics import sum_known
from .sources import LIBRETRANSLATE, PreparedModel


@dataclass(frozen=True)
class BatchedRun:
    model: str
    applicable: bool
    segments: int = 0
    batches: int = 0  # planned requests; a broken batch's unit-by-unit retries are not counted here
    translated: int = 0
    failed: int = 0
    failures: tuple[str, ...] = ()
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_micro_usd: int | None = None
    wall_seconds: float = 0.0


def planned_batches(texts: list[str], settings, source: str, target: str, glossary: tuple = ()) -> tuple[tuple[int, ...], ...]:
    """The core's own grouping of these request texts, as ``execute_batch`` plans it."""
    segments = tuple(PromptSegment(f"s{index}", text) for index, text in enumerate(texts))
    empty = render_prompt(settings.prompt, source, target, (), settings.decoding, glossary)
    overhead = estimate_tokens(empty.system + empty.user, settings.batch)
    return plan_batches(segments, settings.batch, overhead)


def run_batched(prepared: PreparedModel, corpus: Corpus, glossary: tuple = (),
                clock: Callable[[], float] = time.perf_counter) -> BatchedRun:
    label = prepared.spec.label
    if (prepared.spec.provider == LIBRETRANSLATE or prepared.settings is None
            or not callable(getattr(prepared.provider, "execute_batch", None))):
        return BatchedRun(label, applicable=False)
    texts = [segment.request_text for segment in corpus.segments]
    requests = tuple(TranslationProviderRequest(str(uuid4()), text, corpus.source, corpus.target) for text in texts)
    batches = planned_batches(texts, prepared.settings, corpus.source, corpus.target, glossary)
    started = clock()
    results = []
    # The core takes at most 256 requests per call; a corpus is far smaller, but stay inside the bound.
    for start in range(0, len(requests), 256):
        results.extend(prepared.provider.execute_batch(requests[start:start + 256]))
    wall = clock() - started
    succeeded = [result for result in results if result.status is ProviderStatus.SUCCEEDED]
    failures = tuple(sorted({result.failure.code for result in results if result.failure is not None}))
    inputs = sum_known([result.usage.input_tokens for result in results])
    outputs = sum_known([result.usage.output_tokens for result in results])
    cached = sum_known([result.usage.cached_input_tokens or 0 for result in results])
    price = None if prepared.price is None else prepared.price.price
    return BatchedRun(label, True, len(texts), len(batches), len(succeeded), len(results) - len(succeeded), failures,
                      inputs, outputs, cost_micro_usd(price, inputs, outputs, cached), wall)

