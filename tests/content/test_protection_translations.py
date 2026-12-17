"""Correct translations must pass the protected-content check (#464, #465).

The other protection tests prove what is protected. These prove the opposite side, which none caught before:
an ordinary text passes its own check, and a correct Portuguese translation, with names moved where Portuguese
puts them, is accepted. The sentences are written for these tests, after the cases a technical book converted
from PDF exposed.
"""
from __future__ import annotations

import random

import pytest

from ayvu.content import protect_special_terms, protected_content_is_intact

NAMES = ("NVIDIA", "OpenAI", "GPT", "ChatGPT", "SEO", "NewsGuard", "McKinsey", "GitHub", "LLM", "API", "RLHF")
STRUCTURAL = ("http://oreilly.com", "oreilly.com", "https://github.com/x/y", "requirements.txt", "src/app/main.py",
              "--verbose", "`pip install x`", "{name}", "v1.2.3", "snake_case", "load()", "/etc/hosts")
PROSE = ("and/or", "input/output", "read/write", "the model", "is large", "SEO-optimized", "self-driving",
         "25–50%", "e.g.", "Figure 1-2", "(see Chapter 8)", "it’s", "U.S.", "Q&A", "$5", "#1", "100 billion")
MARKUP = ("__AYVU_TAG_0__", "__AYVU_TAG_1__")


def _texts(count: int, seed: int) -> list[str]:
    choice = random.Random(seed)
    pools = (NAMES, STRUCTURAL, PROSE, PROSE)
    texts = []
    for _ in range(count):
        words = [choice.choice(choice.choice(pools)) for _ in range(choice.randint(2, 9))]
        if choice.random() < 0.3:
            at = choice.randrange(len(words))
            words[at] = f"{MARKUP[0]}{words[at]}{MARKUP[1]}"
        texts.append(" ".join(words) + choice.choice(("", ".", "!", "?", ":")))
    return texts


@pytest.mark.parametrize("text", _texts(400, seed=465))
def test_every_text_passes_its_own_check(text):
    assert protected_content_is_intact(text, text)


@pytest.mark.parametrize("text", _texts(200, seed=464))
@pytest.mark.parametrize("names", [True, False])
def test_protection_round_trips(text, names):
    protected = protect_special_terms(text, names=names)

    assert protected.restore(protected.text) == text
    assert protected_content_is_intact(text, protected.restore(protected.text))


@pytest.mark.parametrize("name", NAMES)
def test_names_can_stay_visible_and_move(name):
    text = f"When {name}’s new model shipped, people liked it."

    assert name in protect_special_terms(text, names=False).text
    assert name not in protect_special_terms(text).text
    assert protected_content_is_intact(text, f"Quando o novo modelo da {name} saiu, as pessoas gostaram.")


@pytest.mark.parametrize(("original", "translated"), [
    ("__AYVU_TAG_0__DATA__AYVU_TAG_1__", "__AYVU_TAG_0__DADOS__AYVU_TAG_1__"),
    ("NOTE: see the __AYVU_TAG_0__WARNING__AYVU_TAG_1__ below.",
     "OBSERVAÇÃO: veja o __AYVU_TAG_0__AVISO__AYVU_TAG_1__ abaixo."),
])
def test_a_model_may_translate_an_all_capitals_word_but_not_structure(original, translated):
    # A translator without a model must keep it; a model sees it and knows a heading word from an acronym.
    assert not protected_content_is_intact(original, translated)
    assert protected_content_is_intact(original, translated, names=False)
    assert not protected_content_is_intact(original, translated.replace("__AYVU_TAG_1__", ""), names=False)


CORRECT_TRANSLATIONS = [
    ("NVIDIA’s tools for __AYVU_TAG_0__Acme__AYVU_TAG_1__ and __AYVU_TAG_2__Globex__AYVU_TAG_3__.",
     "As ferramentas da NVIDIA para __AYVU_TAG_0__Acme__AYVU_TAG_1__ e __AYVU_TAG_2__Globex__AYVU_TAG_3__."),
    ("When OpenAI’s newest (GPT) model shipped in 2024, people called it huge.",
     "Quando o modelo mais novo (GPT) da OpenAI saiu em 2024, as pessoas o chamaram de enorme."),
    ("In 2020, OpenAI released GPT-3 with 175 billion parameters, ten times more than before.",
     "Em 2020, a OpenAI lançou o GPT-3, com 175 bilhões de parâmetros, dez vezes mais que antes."),
    ("a few sites with a poor score on __AYVU_TAG_0__NewsGuard’s list of sources__AYVU_TAG_1__.",
     "alguns sites com nota ruim na __AYVU_TAG_0__lista de fontes da NewsGuard__AYVU_TAG_1__."),
    ("Read SEO-optimized text and/or input/output logs.",
     "Leia textos otimizados para SEO e/ou registros de entrada/saída."),
    ("Read __AYVU_TAG_0__SEO__AYVU_TAG_1__-optimized text.",
     "Leia texto __AYVU_TAG_0__SEO__AYVU_TAG_1__-otimizado."),
    ("See http://oreilly.com, or oreilly.com for short.",
     "Veja http://oreilly.com, ou oreilly.com, para abreviar."),
    ("First, run pip install -r requirements.txt.",
     "Primeiro, execute pip install -r requirements.txt."),
    ("McKinsey analysts say AI tools save developers a lot of time.",
     "Analistas da McKinsey dizem que ferramentas de IA poupam muito tempo aos desenvolvedores."),
    ("The ChatGPT and GitHub Copilot apps use an LLM behind an API.",
     "Os apps ChatGPT e GitHub Copilot usam um LLM por trás de uma API."),
    ("Edit src/app/main.py and set {name} to 25–50% of the budget.",
     "Edite src/app/main.py e defina {name} como 25–50% do orçamento."),
]


CORRECT_TRANSLATIONS += [
    ("A flag holds one bit, i.e., on or off, e.g. 1.",
     "Uma flag guarda um bit, isto é, ligada ou desligada, por exemplo 1."),
    ("Most U.S. labs use os.path and np.array.", "A maioria dos laboratórios dos EUA usa os.path e np.array."),
    # A formula from a PDF, one character per tag: the model joined two touching tags by dropping a space.
    ("__AYVU_TAG_0__)__AYVU_TAG_1__ __AYVU_TAG_2__P__AYVU_TAG_3__ (x)", "__AYVU_TAG_0__)__AYVU_TAG_1____AYVU_TAG_2__P__AYVU_TAG_3__ (x)"),
    ("__AYVU_TAG_0__a__AYVU_TAG_1____AYVU_TAG_2__b__AYVU_TAG_3__", "__AYVU_TAG_0__a__AYVU_TAG_1__ __AYVU_TAG_2__b__AYVU_TAG_3__"),
]


@pytest.mark.parametrize(("original", "translated"), CORRECT_TRANSLATIONS)
def test_a_correct_translation_is_accepted(original, translated):
    assert protected_content_is_intact(original, translated)


@pytest.mark.parametrize(("original", "broken"), [
    ("NVIDIA’s tools for Acme.", "As ferramentas da Nvidia para Acme."),
    ("See http://oreilly.com now.", "Veja http://oreilly.org agora."),
    ("Run pip install -r requirements.txt now.", "Execute pip instalar -r requisitos.txt agora."),
    ("__AYVU_TAG_0__NewsGuard__AYVU_TAG_1__ scale.", "escala da NewsGuard."),
])
def test_a_translation_that_breaks_protected_content_is_refused(original, broken):
    assert not protected_content_is_intact(original, broken)
