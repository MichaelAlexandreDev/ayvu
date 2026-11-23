"""What a model run needs, and the fake source that rehearses a run without any provider.

A source turns a ``provider:model`` spec into a ``PreparedModel``: a rich ``TranslationProvider`` plus the
identity a report records. The real source is ``wiring.RealSource``, built by Ayvu's composition; the fake
source here drives Ayvu's real LLM core (prompt, structured output, strict check, cost cap) over a fake
model that answers locally, so a rehearsal exercises everything but the network.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from ayvu.provenance import ProducerIdentity
from ayvu.providers import ResolvedPrice, resolve_price
from ayvu.providers.llm import (
    LLM_CORE_VERSION, FinishReason, LlmSettings, LlmTranslationProvider, ModelResponse,
)
from ayvu.translation import RunMeter

LIBRETRANSLATE = "libretranslate"
OLLAMA = "ollama"
LOCAL_PROVIDERS = (LIBRETRANSLATE, OLLAMA)


class SpecError(ValueError):
    pass


@dataclass(frozen=True)
class ModelSpec:
    """``provider:model``; the model may itself hold colons, as Ollama's ``qwen3:8b`` does."""

    provider: str
    model: str

    @classmethod
    def parse(cls, text: str) -> ModelSpec:
        provider, separator, model = text.partition(":")
        if not separator or not provider.strip() or not model.strip():
            raise SpecError(f"expected provider:model, got {text!r}")
        return cls(provider.strip().lower(), model.strip())

    @property
    def label(self) -> str:
        return f"{self.provider}:{self.model}"


@dataclass
class PreparedModel:
    """One model, ready to translate. ``settings`` is None for a translator that is not an LLM (LibreTranslate)."""

    spec: ModelSpec
    provider: object
    producer: ProducerIdentity
    settings: LlmSettings | None
    price: ResolvedPrice | None
    meter: RunMeter
    consent: dict | None = None
    network_policy: str = "loopback"
    notes: tuple[str, ...] = field(default_factory=tuple)

    def close(self) -> None:
        close = getattr(self.provider, "close", None)
        if close is not None:
            close()


class HarnessRefusal(Exception):
    """A model the harness will not run. ``detail`` is a bounded code; nothing was sent when this is raised."""

    def __init__(self, summary: str, next_step: str = "", detail: str | None = None) -> None:
        super().__init__(summary)
        self.summary, self.next_step, self.detail = summary, next_step, detail


def cap_meter(spec: ModelSpec, price: ResolvedPrice | None, max_cost_micro_usd: int | None) -> RunMeter:
    """The run's meter, as ``translate --max-cost`` builds it: a cap without a known price is refused first."""
    if max_cost_micro_usd is not None and price is None:
        raise HarnessRefusal(f"No price is known for {spec.label}, so --max-cost cannot be enforced. Nothing was sent.",
                             "Run without --max-cost, or choose a model of the dated price table.", "price_unknown")
    return RunMeter(spec.provider, spec.model, price, max_cost_micro_usd=max_cost_micro_usd)


def echo(text: str) -> str:
    return text


class FakeModel:
    """A ``ModelPort`` that answers every segment through ``translate`` and reports token counts.

    Tokens are a quarter of the characters, as a rough stand-in; ``requests`` counts every call.
    """

    def __init__(self, translate: Callable[[str], str] = echo) -> None:
        self.translate = translate
        self.requests = 0

    def complete(self, request) -> ModelResponse:
        self.requests += 1
        segments = json.loads(request.user)["segments"]
        answer = json.dumps({"translations": [{"id": item["id"], "text": self.translate(item["text"])}
                                              for item in segments]}, ensure_ascii=False)
        return ModelResponse(FinishReason.STOP, answer, input_tokens=max(1, len(request.system + request.user) // 4),
                             output_tokens=max(1, len(answer) // 4), cached_input_tokens=0)

    def close(self) -> None:
        pass


class FakeSource:
    """Rehearsal: every spec gets the real LLM core over a ``FakeModel``, priced by the dated table."""

    mode = "fake"

    def __init__(self, translate: Callable[[str], str] = echo) -> None:
        self.translate = translate
        self.models: list[FakeModel] = []

    def prepare(self, spec: ModelSpec, corpus, *, max_cost_micro_usd: int | None) -> PreparedModel:
        price = resolve_price(spec.provider, spec.model)
        meter = cap_meter(spec, price, max_cost_micro_usd)
        model = FakeModel(self.translate)
        self.models.append(model)
        producer = ProducerIdentity("fake", "fake-echo", "harness_fake@1", f"llm_core@{LLM_CORE_VERSION}")
        settings = LlmSettings()
        provider = LlmTranslationProvider(model, producer, settings=settings, meter=meter)
        return PreparedModel(spec, provider, producer, settings, price, meter, network_policy="none",
                             notes=("fake model: no provider was contacted",))

    def close(self) -> None:
        pass
