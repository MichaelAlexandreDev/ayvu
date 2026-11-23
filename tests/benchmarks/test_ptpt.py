"""The European Portuguese markers: what counts, what is only weak, and Brazilian usage that must not count."""
from __future__ import annotations

import pytest

from benchmarks.harness.ptpt import MARKERS, count_markers, markers_in


@pytest.mark.parametrize(("text", "marker"), [
    ("O facto é que ninguém veio.", "facto"),
    ("Abra o menu no ecrã principal.", "ecrã"),
    ("Os utilizadores perderam a sessão.", "utilizador"),
    ("Deixei o telemóvel em casa.", "telemóvel"),
    ("Apanhou o autocarro das oito.", "autocarro"),
    ("Tomaram o pequeno-almoço cedo.", "pequeno-almoço"),
    ("Onde fica a casa de banho?", "casa de banho"),
    ("Perdi o contacto dela.", "contacto"),
    ("Ela estava a ler junto à janela.", "estar a + infinitive"),
    ("Estou a pôr a mesa.", "estar a + infinitive"),
    ("Ele deu-mo ontem.", "contracted clitic"),
    ("Já lho disse.", None),  # proclitic contraction: not matched, so the list stays conservative
    ("Tu podes ir agora.", "podes"),
    ("Diga-me a verdade.", "enclitic -me/-te"),
    ("Quero dizer-te uma coisa.", "enclitic -me/-te"),
])
def test_european_markers_are_found(text, marker):
    found = markers_in(text)
    assert (marker in found) if marker else not found


@pytest.mark.parametrize("text", [
    "Isso é, de facto, um problema.",          # the Latin phrase is Brazilian too
    "Ipso facto, a reunião acabou.",
    "Eles estão a par de tudo.",              # "estar a par" is Brazilian
    "Estava a dez metros da porta.",          # "a" + a number, not an infinitive
    "Ela sentou-se e calou-se.",              # -se enclisis is normal written Brazilian Portuguese
    "Disse-lhe que voltaria.",                # so is -lhe
    "Um bem-te-vi cantou no quintal.",         # a hyphenated noun, not a clitic
    "Um comboio de caminhões passou.",        # a convoy in Brazil
    "Ele equipa o barco.",                    # the verb equipar
    "O fato é que ninguém veio, e o contato caiu.",
])
def test_brazilian_usage_is_not_counted(text):
    assert markers_in(text) == {}


def test_counts_split_strong_from_weak_markers_per_model():
    counted = count_markers(["O facto é que o utilizador estava a ler.", "Diga-me.", "Tudo certo.", ""])
    assert (counted.strong, counted.weak, counted.segments_with_strong) == (3, 1, 1)
    assert counted.by_marker == {"enclitic -me/-te": 1, "estar a + infinitive": 1, "facto": 1, "utilizador": 1}


def test_every_marker_is_named_and_only_podes_and_enclisis_are_weak():
    assert len({marker.name for marker in MARKERS}) == len(MARKERS)
    assert {marker.name for marker in MARKERS if not marker.strong} == {"podes", "enclitic -me/-te"}
