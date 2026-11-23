"""The blind human pairwise review: a private form of seeded pairs, its key, and the score of a filled form.

After a run, ``<report>-blind.csv`` holds pairs of two translations of the same source, in random order, with
no model named: ``pair_id, source, text_a, text_b, choice``. The reviewer writes ``A``, ``B`` or ``tie`` (also
``empate``) in ``choice``. ``<report>-blind-key.json`` maps each pair to its models and to the MQM judges'
penalties for both texts. Both hold review data, so git ignores them.

Pairs are drawn from prose, dialogue and paragraph segments both models translated, with ``random.Random(seed)``
so the same run and seed give the same form. They are mostly LibreTranslate against the cheapest model of each
remote provider, and that cheap model against the provider's dearer ones; without such models, any two models.

``--score-blind FORM.csv`` counts each model's wins and ties, and the agreement rate: the share of answered
pairs, with penalties from the judges, where the reviewer's choice equals the judges' (the lower penalty, or
``tie`` when equal). A low rate means the judge does not measure what the reviewer sees.
"""
from __future__ import annotations

import csv
import json
import random
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from .corpus import Corpus
from .execution import ModelRun
from .metrics import TRANSLATED
from .mqm import preference
from .sources import LIBRETRANSLATE

BLIND_KINDS = ("prose", "dialogue", "paragraph")
FORM_COLUMNS = ("pair_id", "source", "text_a", "text_b", "choice")
KEY_SCHEMA = "ayvu-blind-review-key"
DEFAULT_PAIRS, DEFAULT_SEED = 12, 378
_CHOICES = {"a": "A", "b": "B", "tie": "tie", "empate": "tie"}


class BlindError(ValueError):
    pass


def _price(run: ModelRun):
    price = run.prepared.price
    return None if price is None else (price.price.output, price.price.input)


def pair_kinds(runs: list[ModelRun]) -> list[tuple[str, str]]:
    """The model pairs to draw from: LibreTranslate vs each cheap model, and each cheap model vs its dearer siblings."""
    remote = [run for run in runs if run.prepared.spec.provider not in (LIBRETRANSLATE, "ollama") and _price(run)]
    providers = sorted({run.prepared.spec.provider for run in remote})
    cheap, dear = [], []
    for provider in providers:
        mine = sorted((run for run in remote if run.prepared.spec.provider == provider), key=_price)
        cheap.append(mine[0].prepared.spec.label)
        dear += [(mine[0].prepared.spec.label, run.prepared.spec.label) for run in mine[1:]]
    libre = [run.prepared.spec.label for run in runs if run.prepared.spec.provider == LIBRETRANSLATE]
    kinds = [(lt, model) for lt in libre for model in cheap] + dear
    if kinds:
        return kinds
    labels = [run.prepared.spec.label for run in runs]
    return [(a, b) for index, a in enumerate(labels) for b in labels[index + 1:]]


@dataclass(frozen=True)
class Pair:
    pair_id: str
    segment_id: str
    kind: str
    source: str
    a: str
    b: str
    text_a: str
    text_b: str


def draw_pairs(runs: list[ModelRun], corpus: Corpus, count: int = DEFAULT_PAIRS, seed: int = DEFAULT_SEED) -> list[Pair]:
    rng = random.Random(seed)
    outputs = {(run.prepared.spec.label, item.segment_id): item.output_text for run in runs for item in run.results
               if item.status == TRANSLATED and (item.output_text or "").strip()}
    segments = [segment for segment in corpus.segments if segment.kind in BLIND_KINDS]
    kinds = pair_kinds(runs)
    drawn, used = [], Counter()
    for index in range(count * 4):  # a model pair without a common segment is skipped, never forced
        if len(drawn) == count or not kinds:
            break
        first, second = kinds[index % len(kinds)]
        common = [segment for segment in segments if (first, segment.id) in outputs and (second, segment.id) in outputs
                  and (first, second, segment.id) not in {(p.a, p.b, p.segment_id) for p in drawn}
                  and (second, first, segment.id) not in {(p.a, p.b, p.segment_id) for p in drawn}]
        if not common:
            continue
        fewest = min(used[segment.id] for segment in common)
        segment = rng.choice([segment for segment in common if used[segment.id] == fewest])
        used[segment.id] += 1
        a, b = (first, second) if rng.random() < 0.5 else (second, first)
        drawn.append(Pair("", segment.id, segment.kind, segment.source_text, a, b, outputs[(a, segment.id)],
                          outputs[(b, segment.id)]))
    rng.shuffle(drawn)
    return [replace(pair, pair_id=f"p{index + 1:02d}") for index, pair in enumerate(drawn)]


def write_blind(directory: Path, stem: str, run_id: str, pairs: list[Pair], penalties: dict[tuple[str, str], float],
                seed: int) -> tuple[Path, Path]:
    form, key = directory / f"{stem}-blind.csv", directory / f"{stem}-blind-key.json"
    with form.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FORM_COLUMNS)
        for pair in pairs:
            writer.writerow((pair.pair_id, pair.source, pair.text_a, pair.text_b, ""))
    data = {"schema": KEY_SCHEMA, "version": 1, "run_id": run_id, "seed": seed, "pairs": [
        {"pair_id": pair.pair_id, "segment_id": pair.segment_id, "kind": pair.kind, "a": pair.a, "b": pair.b,
         "mqm_a": penalties.get((pair.a, pair.segment_id)), "mqm_b": penalties.get((pair.b, pair.segment_id))}
        for pair in pairs]}
    key.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return form, key


def key_path(form: Path) -> Path:
    name = form.name.removesuffix(".csv").removesuffix("-blind")
    return form.with_name(f"{name}-blind-key.json")


@dataclass(frozen=True)
class BlindScore:
    answered: int
    unanswered: int
    wins: dict[str, int]
    ties: dict[str, int]
    appearances: dict[str, int]
    compared: int  # answered pairs the judges also scored
    agreed: int

    @property
    def agreement(self) -> float | None:
        return None if self.compared == 0 else self.agreed / self.compared


def score_blind(form: Path, key: Path) -> BlindScore:
    data = json.loads(key.read_text(encoding="utf-8"))
    if data.get("schema") != KEY_SCHEMA:
        raise BlindError(f"{key} is not a blind review key")
    pairs = {item["pair_id"]: item for item in data["pairs"]}
    with form.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    wins, ties, seen = Counter(), Counter(), Counter()
    answered = unanswered = compared = agreed = 0
    for row in rows:
        pair = pairs.get(row.get("pair_id", ""))
        if pair is None:
            raise BlindError(f"pair {row.get('pair_id')!r} is not in the key")
        raw = (row.get("choice") or "").strip().lower()
        if not raw:
            unanswered += 1
            continue
        if raw not in _CHOICES:
            raise BlindError(f"pair {pair['pair_id']}: choice must be A, B or tie, not {raw!r}")
        choice = _CHOICES[raw]
        answered += 1
        seen.update((pair["a"], pair["b"]))
        if choice == "tie":
            ties.update((pair["a"], pair["b"]))
        else:
            wins[pair["a"] if choice == "A" else pair["b"]] += 1
        judged = preference(pair.get("mqm_a"), pair.get("mqm_b"))
        if judged is not None:
            compared += 1
            agreed += judged == choice
    return BlindScore(answered, unanswered, dict(wins), dict(ties), dict(seen), compared, agreed)


def render_score(score: BlindScore) -> str:
    lines = [f"Blind review: {score.answered} pairs answered, {score.unanswered} left blank.", "",
             "| Model | Pairs | Wins | Ties | Losses |", "| --- | --- | --- | --- | --- |"]
    for model in sorted(score.appearances):
        shown, won, tied = score.appearances[model], score.wins.get(model, 0), score.ties.get(model, 0)
        lines.append(f"| `{model}` | {shown} | {won} | {tied} | {shown - won - tied} |")
    rate = "n/a" if score.agreement is None else f"{100 * score.agreement:.0f}%"
    lines += ["", f"Agreement with the MQM judges: {rate} ({score.agreed} of {score.compared} pairs the judges scored)."]
    return "\n".join(lines) + "\n"
