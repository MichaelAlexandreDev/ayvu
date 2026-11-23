"""A work profile (#418) and a fake model that writes one, for tests that drive the real LLM core.

The profile is invented and describes no real book. The fake answers through the profile schema the way a
model would, and records every request it was handed; nothing leaves the process.
"""
from __future__ import annotations

import json
from copy import deepcopy

from ayvu.providers.llm import FinishReason, ModelResponse, profile_from_mapping

PROFILE = {
    "genre": "Conto de Natal: novela curta de fantasia moral.",
    "period_and_setting": "Londres vitoriana, por volta de 1843, na véspera de Natal.",
    "narrator": "Terceira pessoa, onisciente, irônico e afetuoso.",
    "register": "Formal e literário; os diálogos são mais coloquiais.",
    "forms_of_address": "O sobrinho chama o protagonista de 'tio'; estranhos usam 'o senhor'.",
    "dialogue_convention": "em_dash",
    "recurring_names": [
        {"name": "Scrooge", "decision": "keep", "note": "Nome do protagonista."},
        {"name": "Humbug", "decision": "translate", "note": "Interjeição de desprezo: 'Balela!'."},
    ],
    "notes": "A ironia do narrador é parte do tom.",
}


def profile_mapping(**changes) -> dict:
    value = deepcopy(PROFILE)
    value.update(changes)
    return value


def work_profile(**changes):
    return profile_from_mapping(profile_mapping(**changes))


def profile_answer(**changes) -> str:
    return json.dumps(profile_mapping(**changes), ensure_ascii=False)


class FakeProfileModel:
    """Each call takes the next scripted step: an exception to raise, a ``ModelResponse`` or a text to answer."""

    def __init__(self, *script) -> None:
        self.script = list(script)
        self.requests = []
        self.closed = 0

    def complete(self, request):
        self.requests.append(request)
        step = self.script.pop(0) if self.script else profile_answer()
        if isinstance(step, Exception):
            raise step
        if isinstance(step, ModelResponse):
            return step
        return ModelResponse(FinishReason.STOP, step, input_tokens=1000, output_tokens=300)

    def close(self) -> None:
        self.closed += 1
