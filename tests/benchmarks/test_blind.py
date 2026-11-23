"""The blind pairwise review: seeded pairs, a form that names no model, its key, and the score of a filled form."""
from __future__ import annotations

import csv
import json
from collections import Counter
from decimal import Decimal

import pytest

from ayvu.providers import ModelPrice, PriceSource, ResolvedPrice
from benchmarks.harness.blind import (
    FORM_COLUMNS, BlindError, draw_pairs, key_path, pair_kinds, render_score, score_blind, write_blind,
)
from benchmarks.harness.corpus import load_corpus
from benchmarks.harness.metrics import TRANSLATED, SegmentResult
from tests.benchmarks.bench_support import CORPUS, isolated, model_run, run  # noqa: F401


def _price(output):
    return ResolvedPrice(ModelPrice(Decimal("0.1"), Decimal(output)), PriceSource.TABLE, "2026-11-21")


def _output(index, segment):
    return f"saída {index}: {segment.source_text[:24]}"


def _runs(corpus):
    def results(index):
        return [SegmentResult(segment.id, segment.kind, TRANSLATED, output_text=_output(index, segment))
                for segment in corpus.segments]
    labels = {"libretranslate:local": "0", "ollama:llama3.2:3b": "0", "anthropic:claude-haiku-5-5": "0.5",
              "anthropic:claude-sonnet-5-5": "10", "openai:gpt-6-luna": "0.5", "openai:gpt-6.2-sol": "10"}
    return [model_run(label, results(index), price=_price(output)) for index, (label, output) in enumerate(labels.items())]


def test_pairs_are_libretranslate_against_the_cheap_models_and_cheap_against_dear():
    kinds = pair_kinds(_runs(load_corpus(CORPUS)))
    assert kinds == [("libretranslate:local", "anthropic:claude-haiku-5-5"), ("libretranslate:local", "openai:gpt-6-luna"),
                     ("anthropic:claude-haiku-5-5", "anthropic:claude-sonnet-5-5"),
                     ("openai:gpt-6-luna", "openai:gpt-6.2-sol")]
    two = _runs(load_corpus(CORPUS))[1:3]  # Ollama and one remote model only: any two models
    assert pair_kinds(two) == [("ollama:llama3.2:3b", "anthropic:claude-haiku-5-5")]


def test_twelve_seeded_pairs_are_reproducible_and_drawn_from_prose_dialogue_and_paragraphs():
    corpus = load_corpus(CORPUS)
    runs = _runs(corpus)
    pairs = draw_pairs(runs, corpus, 12, seed=7)
    assert pairs == draw_pairs(runs, corpus, 12, seed=7) and pairs != draw_pairs(runs, corpus, 12, seed=8)
    assert [pair.pair_id for pair in pairs] == [f"p{index:02d}" for index in range(1, 13)]
    assert {pair.kind for pair in pairs} <= {"prose", "dialogue", "paragraph"}
    kinds = {frozenset((pair.a, pair.b)) for pair in pairs}
    assert len(kinds) == 4 and len({(pair.segment_id, frozenset((pair.a, pair.b))) for pair in pairs}) == 12
    index = {run.prepared.spec.label: number for number, run in enumerate(runs)}
    by_id = {segment.id: segment for segment in corpus.segments}
    for pair in pairs:
        assert pair.text_a == _output(index[pair.a], by_id[pair.segment_id])
        assert pair.text_b == _output(index[pair.b], by_id[pair.segment_id])


def test_a_pair_needs_both_models_to_have_translated_the_segment():
    corpus = load_corpus(CORPUS)
    runs = _runs(corpus)
    runs[0].results = runs[0].results[:1]  # LibreTranslate translated lit-01 only
    pairs = draw_pairs(runs, corpus, 12, seed=1)
    assert all(pair.segment_id == "lit-01" for pair in pairs if "libretranslate:local" in (pair.a, pair.b))


def _written(tmp_path):
    corpus = load_corpus(CORPUS)
    runs = _runs(corpus)
    pairs = draw_pairs(runs, corpus, 4, seed=3)
    penalties = {(pair.a, pair.segment_id): 0.0 for pair in pairs} | {(pair.b, pair.segment_id): 5.0 for pair in pairs[:2]}
    penalties |= {(pair.b, pair.segment_id): 0.0 for pair in pairs[2:]}
    form, key = write_blind(tmp_path, "2026-11-23-abc", "abc", pairs, penalties, 3)
    return pairs, form, key


def test_the_form_names_no_model_and_the_key_maps_each_pair(tmp_path):
    pairs, form, key = _written(tmp_path)
    assert (form.name, key.name) == ("2026-11-23-abc-blind.csv", "2026-11-23-abc-blind-key.json")
    rows = list(csv.reader(form.open(encoding="utf-8")))
    assert tuple(rows[0]) == FORM_COLUMNS and len(rows) == 5 and all(row[4] == "" for row in rows[1:])
    text = form.read_text(encoding="utf-8")
    for hidden in ("libretranslate", "ollama", "anthropic", "openai", "haiku", "luna", *(pair.segment_id for pair in pairs)):
        assert hidden not in text
    data = json.loads(key.read_text(encoding="utf-8"))
    assert data["seed"] == 3 and [item["pair_id"] for item in data["pairs"]] == [pair.pair_id for pair in pairs]
    assert data["pairs"][0]["mqm_a"] == 0.0 and data["pairs"][0]["mqm_b"] == 5.0
    assert key_path(form) == key


def _fill(form, choices):
    rows = list(csv.reader(form.open(encoding="utf-8")))
    for row, choice in zip(rows[1:], choices):
        row[4] = choice
    with form.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)


def test_a_filled_form_gives_wins_ties_and_the_agreement_with_the_judges(tmp_path):
    pairs, form, key = _written(tmp_path)
    _fill(form, ["A", "b", "tie", ""])  # judges: A, A, tie, tie
    score = score_blind(form, key)
    assert (score.answered, score.unanswered, score.compared, score.agreed) == (3, 1, 3, 2)
    assert score.agreement == pytest.approx(2 / 3)
    assert Counter(score.wins) == Counter([pairs[0].a, pairs[1].b])
    assert Counter(score.ties) == Counter([pairs[2].a, pairs[2].b])
    text = render_score(score)
    assert "Agreement with the MQM judges: 67% (2 of 3 pairs the judges scored)." in text


def test_an_unknown_choice_or_pair_is_an_error(tmp_path):
    _pairs, form, key = _written(tmp_path)
    _fill(form, ["maybe"])
    with pytest.raises(BlindError, match="choice must be A, B or tie"):
        score_blind(form, key)
    _fill(form, ["empate"])
    assert score_blind(form, key).ties
    form.write_text("pair_id,source,text_a,text_b,choice\np99,x,y,z,A\n", encoding="utf-8")
    with pytest.raises(BlindError, match="not in the key"):
        score_blind(form, key)


def test_score_blind_runs_from_the_command_without_a_mode_or_models(isolated):
    _pairs, form, _key = _written(isolated)
    _fill(form, ["A", "A", "B", "tie"])
    outcome = run(isolated, "--score-blind", str(form))
    assert outcome.code == 0, outcome.text
    assert "Blind review: 4 pairs answered, 0 left blank." in outcome.text and "Agreement with the MQM judges" in outcome.text
    missing = run(isolated, "--score-blind", str(isolated / "nope-blind.csv"))
    assert missing.code == 2 and "could not read" in missing.text
