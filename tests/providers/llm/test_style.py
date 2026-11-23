"""The translation style (#419): the style texts, the reader's note, prompt v3 and the semantic identity."""
from __future__ import annotations

import json

import pytest

from ayvu.providers.llm import (
    DEFAULT_PROMPT, DEFAULT_STYLE, MAX_STYLE_NOTE_CHARS, PROMPT_V2, REDO_PROMPTS, STYLE_PROMPTS, STYLE_TEXT, STYLES,
    DecodingSettings, LlmCoreError, LlmSettings, LlmTranslationProvider, PromptSegment, StyleChoice, check_note,
    note_reference, render_prompt,
)
from tests.support.llm_fakes import LLM_PRODUCER, FakeModel, unit_request
from tests.support.work_profile_fakes import work_profile

SEGMENTS = (PromptSegment("s0", "Hello world."),)
NOTE = "diálogos com travessão, sem tu"


def test_the_styles_are_the_owner_s_three_and_balanced_is_the_default():
    assert STYLES == ("fluente", "equilibrado", "epoca") and DEFAULT_STYLE == "equilibrado"
    assert StyleChoice() == StyleChoice("equilibrado", None)
    assert STYLE_TEXT["fluente"].startswith("Fluent and contemporary.")
    assert STYLE_TEXT["equilibrado"].startswith("Balanced.") and STYLE_TEXT["epoca"].startswith("Faithful to the period.")


def test_each_style_has_its_own_v3_prompt_with_the_profile_rule_of_v2_and_the_answer_rule_last():
    profile_rule = PROMPT_V2.system.rsplit(" Answer only", 1)[0].split(" 5. ", 1)[1].split(" ", 1)[1]
    digests = set()
    for style in STYLES:
        prompt = STYLE_PROMPTS[style]
        assert prompt.revision == 3 and STYLE_TEXT[style] in prompt.system and profile_rule in prompt.system
        assert '"style_note", when present' in prompt.system and "reviewer_note" not in prompt.system
        assert prompt.system.endswith('Answer only with JSON of the form {"translations": [{"id": "...", "text": "..."}]}.')
        assert all(STYLE_TEXT[other] not in prompt.system for other in STYLES if other != style)
        digests.add(prompt.digest)
    assert len(digests) == 3 and DEFAULT_PROMPT is STYLE_PROMPTS["equilibrado"]


def test_the_redo_prompt_adds_only_the_reviewer_rule_and_is_never_a_run_s_prompt():
    for style in STYLES:
        redo = REDO_PROMPTS[style].system
        assert '"reviewer_note", when present' in redo and redo.endswith(STYLE_PROMPTS[style].system.rsplit(". ", 1)[1])
        assert REDO_PROMPTS[style].digest != STYLE_PROMPTS[style].digest
        with pytest.raises(LlmCoreError, match="invalid_llm_settings"):
            LlmSettings(prompt=REDO_PROMPTS[style], style=style)


@pytest.mark.parametrize("value,expected", [
    (None, None), ("", None), ("   ", None), (f"  {NOTE}\n", NOTE), ("linha um\nlinha dois", "linha um\nlinha dois"),
    ("x" * MAX_STYLE_NOTE_CHARS, "x" * MAX_STYLE_NOTE_CHARS),
])
def test_a_note_is_trimmed_and_an_empty_one_is_no_note(value, expected):
    assert check_note(value) == expected


@pytest.mark.parametrize("value,code", [
    ("x" * (MAX_STYLE_NOTE_CHARS + 1), "style_note_too_long"), ("bell\x07", "invalid_style_note"), (7, "invalid_style_note"),
])
def test_a_note_too_long_or_with_control_characters_is_refused(value, code):
    with pytest.raises(LlmCoreError, match=code):
        check_note(value)


def test_a_choice_checks_its_style_and_never_shows_the_note():
    assert StyleChoice.of("fluente", f" {NOTE} ") == StyleChoice("fluente", NOTE)
    for bad in ({"style": "moderno"}, {"style": "fluente", "note": f" {NOTE}"}):
        with pytest.raises(LlmCoreError):
            StyleChoice(**bad)
    assert NOTE not in repr(StyleChoice("epoca", NOTE)) and "note=True" in repr(StyleChoice("epoca", NOTE))
    assert StyleChoice("epoca", NOTE).note_reference == note_reference(NOTE) and StyleChoice().note_reference is None


def test_the_note_travels_as_data_after_the_profile_and_only_when_there_is_one():
    request = render_prompt(DEFAULT_PROMPT, "en", "pt", SEGMENTS, DecodingSettings(), (), work_profile(), NOTE)
    document = json.loads(request.user)
    assert list(document) == ["source_language", "target_language", "segments", "work_profile", "style_note"]
    assert document["style_note"] == NOTE and NOTE not in request.system
    assert "style_note" not in json.loads(render_prompt(DEFAULT_PROMPT, "en", "pt", SEGMENTS, DecodingSettings()).user)
    with pytest.raises(LlmCoreError, match="invalid_prompt_input"):
        render_prompt(DEFAULT_PROMPT, "en", "pt", SEGMENTS, DecodingSettings(), (), None, 7)


def test_the_style_and_the_note_s_digest_are_semantic_identity():
    def parameters(settings):
        return dict((key, value) for key, _kind, value in settings.semantics().generation_parameters)

    plain = LlmSettings()
    assert parameters(plain)["translation_style"] == "equilibrado" and "style_note" not in parameters(plain)
    semantics = {style: LlmSettings().with_style(StyleChoice(style)).semantics() for style in STYLES}
    assert len({value.prompt_snapshot for value in semantics.values()}) == 3
    assert semantics["equilibrado"] == plain.semantics()
    noted = LlmSettings().with_style(StyleChoice("equilibrado", NOTE))
    assert parameters(noted)["style_note"] == note_reference(NOTE) and NOTE not in repr(noted.semantics())
    assert noted.semantics() != plain.semantics()
    assert noted.semantics() != LlmSettings().with_style(StyleChoice("equilibrado", NOTE + ".")).semantics()
    assert noted.semantics() == LlmSettings().with_style(StyleChoice("equilibrado", NOTE)).semantics()


def test_settings_refuse_a_style_that_does_not_match_its_prompt_or_a_note_without_v3():
    from ayvu.providers.llm import PROMPT_V1
    for bad in ({"style": "moderno"}, {"style": "fluente"}, {"style_note": " x"},
                {"prompt": PROMPT_V1, "style_note": "x"}):
        with pytest.raises(LlmCoreError, match="invalid_llm_settings"):
            LlmSettings(**bad)
    with pytest.raises(LlmCoreError, match="invalid_llm_settings"):
        LlmSettings().with_style("fluente")
    assert LlmSettings().with_work_profile(work_profile()).with_style(StyleChoice("epoca")).work_profile == work_profile()


def test_the_provider_sends_the_style_and_the_note_in_every_batch():
    requests = tuple(unit_request(index, f"Sentence {index} of the chapter.") for index in range(6))
    model = FakeModel()
    settings = LlmSettings().with_style(StyleChoice("fluente", NOTE))
    LlmTranslationProvider(model, LLM_PRODUCER, settings=settings).execute_batch(requests)
    assert model.requests and all(request.system == STYLE_PROMPTS["fluente"].system
                                  and json.loads(request.user)["style_note"] == NOTE for request in model.requests)
