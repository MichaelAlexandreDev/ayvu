# Provider evaluation harness

This harness compares LibreTranslate with LLM providers and models on one corpus, in quality, safety, glossary
adherence, latency and cost ([#378](https://github.com/MichaelAlexandreDev/ayvu/issues/378)). It writes a
Markdown report and a JSON file with every per-segment result, and a private form for a blind human review. The
runs of 2026-11-23 are summarized in [`reports/2026-11-23-summary.md`](reports/2026-11-23-summary.md), and the
recommended translator per use case is the Proposed
[decision record](../docs/architecture/decisions/llm-provider-defaults.md).

The harness lives outside `src/`. It is not part of the installed package, and nothing in CI ever runs a real
provider. Its unit and smoke tests in `tests/benchmarks/` run in the default `pytest` run with fake providers
and fake transports only.

## One command, three modes

```bash
uv run python benchmarks/run_eval.py --models PROVIDER:MODEL [PROVIDER:MODEL ...] (--dry-run | --fake | --real)
```

A model is `provider:model`, for example `libretranslate:my-label`, `ollama:qwen3:8b`,
`anthropic:claude-haiku-5-5` or `openai:gpt-6-luna`. LibreTranslate's model is the label you declare for it
(`translator_models.libretranslate`); there is no default label.

| Mode | What it does |
| --- | --- |
| `--dry-run` | Estimates calls, tokens and cost of the translations, the per-book pass and the judges, with Ayvu's estimators and the dated price table. Sends nothing and needs no server, key or consent. |
| `--fake` | Rehearses the whole run (translation, judges, blind form) with fake models that echo the source, through Ayvu's real LLM core, LLM review and cost meter. Contacts no provider; the report is named `*-fake.md` and says it is not a measurement. |
| `--real` | Uses Ayvu's real provider adapters, prepared by the CLI's own composition (`ayvu.composition.cli.run_translation_preflight`), under Ayvu's network policy and remote consent. |

Without one of these flags nothing runs. `--score-blind FORM.csv` (below) needs no mode.

| Option | Meaning |
| --- | --- |
| `--judges PROVIDER:MODEL ...` | The MQM judges. Each judges the models of the other providers. |
| `--reuse RESULTS.json` | Take matching answers from an earlier run's results instead of paying again. Repeat per file. |
| `--segments ID ...` | Run only these segments (for example a slow local model on a few). |
| `--segment-timeout SECONDS` | A segment's time limit. It is also each request's HTTP timeout, so no call outlasts it. |
| `--batched` | After the per-segment pass, translate the corpus again in the LLM core's batches (per-book measure). |
| `--max-cost USD` | The cap of each model run and of each judge, with Ayvu's own meter. |
| `--blind-pairs N`, `--blind-seed N` | Pairs in the blind form (12) and their seed (378). |

### Dry run first

Always run `--dry-run` with the exact command before a paid run, and read the estimate. It prints the estimated
cost and the worst case: the full output allowance of every call, which is what a cost cap reserves. With
`--reuse`, it counts only the segments that would be sent.

```bash
uv run python benchmarks/run_eval.py --dry-run --max-cost 0.25 --batched \
  --models libretranslate:local ollama:llama3.2:3b anthropic:claude-haiku-5-5 anthropic:claude-sonnet-5-5 \
  openai:gpt-6-luna openai:gpt-6.2-sol \
  --judges anthropic:claude-haiku-5-5 openai:gpt-6-luna \
  --reuse benchmarks/reports/EARLIER-PAID.json --reuse benchmarks/reports/EARLIER-LT.json \
  --reuse benchmarks/reports/EARLIER-LLAMA.json
```

The dry run matches reused segments by model, prompt, request text and glossary; the run itself also checks the
producer as served (for Ollama, the digest) and the decoding settings, so it may send a segment the dry run
counted as reused, never the other way round.

### A free local run

Start LibreTranslate (with English and Portuguese) on port 5000 and Ollama with the models installed. Run one
local model per process, so the machine runs one model at a time:

```bash
uv run python benchmarks/run_eval.py --real --models libretranslate:local
uv run python benchmarks/run_eval.py --real --models ollama:llama3.2:3b
uv run python benchmarks/run_eval.py --real --retries 0 --segment-timeout 600 --models ollama:qwen3:8b \
  --segments lit-01 lit-02 lit-04 lit-07 tec-01 tec-06 mkp-01 mkp-05
```

`--libretranslate-url` and `--ollama-url` change the addresses; the default network policy allows only loopback.
A segment that reaches `--segment-timeout` fails with `segment_timeout` (or the transport's timeout) and the run
moves on; `--retries 0` keeps a failed request from being sent once more after the limit.

### A paid run

A remote provider, as a model or as a judge, needs three things, checked in this order before any corpus text
leaves the machine:

1. `--network-policy remote`: only HTTPS to the hosts the provider's adapter declares.
2. The key in the provider's standard environment variable (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`), read by
   Ayvu's adapter as an opaque reference. The harness never reads, prints or stores it.
3. `--consent-remote PROVIDER`, once per remote provider: your agreement that the corpus, and for a judge the
   translations, go to that provider. It is the developer mode's explicit answer to Ayvu's egress consent notice.
   The harness has no project, so the consent is not recorded anywhere; the report states when it was given and
   for which notice version.

```bash
uv run python benchmarks/run_eval.py --real --max-cost 0.25 --network-policy remote --batched \
  --consent-remote anthropic --consent-remote openai \
  --models libretranslate:local ollama:llama3.2:3b anthropic:claude-haiku-5-5 anthropic:claude-sonnet-5-5 \
  openai:gpt-6-luna openai:gpt-6.2-sol \
  --judges anthropic:claude-haiku-5-5 openai:gpt-6-luna \
  --reuse benchmarks/reports/EARLIER-PAID.json --reuse benchmarks/reports/EARLIER-LT.json \
  --reuse benchmarks/reports/EARLIER-LLAMA.json
```

LibreTranslate and Ollama must be running, since the segments no earlier run translated (the new paragraphs, and
any that failed) are sent to them. Every model and every judge is prepared before any segment is sent: an unknown
price under `--max-cost`, a refused network policy, a missing key or a missing consent stops the whole run with
nothing translated.

To judge a model that ran in its own process (such as `qwen3:8b` above), run it again with `--reuse` of its
results, the same `--segments` and the judges: every segment is reused, so only the judges are paid.

### The cost cap

`--max-cost USD` caps each model run, and each judge on its own meter, as `--max-cost` of `ayvu translate` and
`ayvu ai-review` do: before each call the LLM core reserves the call's worst case, and a call that would pass the
cap is never sent. A model then stops cleanly, its remaining segments are marked `not_run`; a judge's remaining
segments are not judged. The report says where each stopped. A cap on a model or judge without a known price is
refused before anything is sent. Local providers cost nothing. `--batched` shares the model's meter, so the cap
covers both passes of a model.

`--effort` sets the reasoning effort of the remote models and judges (`low` by default, as in Ayvu).

## Quality: the MQM judges

MQM counts a translation's errors by category and severity. The judge is Ayvu's own LLM review (AI-10,
`ayvu.providers.llm.LlmReviewer`), prepared as `ayvu ai-review` prepares its reviewer: the same preflight, review
prompt and strict schema, the model's batch policy and decoding settings, and its own meter. No new prompt or HTTP
client is involved.

- **Cross-provider.** A judge never judges its own provider: an Anthropic model is judged by the OpenAI judge and
  the other way round. LibreTranslate and Ollama are judged by every judge, and the scores are averaged.
- **Blind.** The judge sees the source, the final translation and the glossary rules found in them, under prompt
  ids; never the model, the provider or the segment id. The target language is the one the translators were asked
  for (`pt`), so a judge does not penalise a variant a model was not asked to avoid; the European Portuguese check
  below reports it.
- **Score.** A segment's penalty is its finding's severity: minor 1, major 5, critical 10, none 0. Ayvu's review
  gives one finding per segment, its most important, so a segment with several errors counts one. A judge's score
  is the penalty per 100 source words of the segments it judged; a model's score is the mean over its judges,
  overall and per segment kind. Lower is better. Findings are also counted by category and severity.
- A judge failure (refusal, invalid answer, the cap) judges nothing and is counted apart, never as a score.

## The blind human review

After a run, the harness writes two private files next to the report: `<report>-blind.csv` with 12 pairs
(`pair_id, source, text_a, text_b, choice`) and `<report>-blind-key.json` with each pair's models and the judges'
penalties. Pairs are seeded and reproducible, drawn from prose, dialogue and paragraph segments: mostly
LibreTranslate against the cheapest model of each remote provider, and that model against the provider's dearer
ones. Git ignores both files, since they hold review data.

1. Open the form in a spreadsheet and, for each pair, write `A`, `B` or `tie` in `choice` (about 15 minutes). Do
   not open the key first.
2. Score it:

   ```bash
   uv run python benchmarks/run_eval.py --score-blind benchmarks/reports/<report>-blind.csv
   ```

It prints each model's wins, ties and losses, and the agreement rate between your choices and the judges' (the
lower penalty, or a tie when equal). A low rate means the judge does not measure what a reader sees.

## The other measures

- **Strict check:** Ayvu's own result check on the provider's first answer (placeholders and protected parts).
- **Glossary:** required and forbidden terms, on the provider's output and after Ayvu's glossary step.
- **European Portuguese markers** (`harness/ptpt.py`): a small list counted in each model's outputs. Strong
  markers are words a Brazilian text practically never uses (`facto` outside `de facto`, `ecrã`, `utilizador`,
  `telemóvel`, `autocarro`, `pequeno-almoço`, `casa de banho`, `contacto`, `estar a` + infinitive, contracted
  clitics such as `deu-mo`). Weak markers also occur in formal or literary Brazilian writing (`podes`, an enclitic
  `-me` or `-te` such as `diga-me`); only a difference between models means anything. It is a signal, not a
  classifier: the module documents the words left out on purpose to avoid false positives.
- **chrF++** (secondary): against the references, sacrebleu-compatible, implemented in `harness/chrf.py`.
- **Latency, tokens and cost:** p50 and p95 per segment, wall time, tokens and cost of this run's new calls, and
  the earlier tokens and cost of reused segments, apart.
- **Per book (`--batched`):** the whole corpus through the LLM core's `execute_batch` with the model's batch
  policy, so the instructions and glossary are paid once per batch. Ayvu's book pipeline sends one unit per
  request today, so this is what the core's batching would cost, next to the per-segment default. Each segment
  then goes through the per-segment stages, answered from its batch (a request the batches did not hold is sent
  alone and counted as a single call), and with `--judges` the batched translations are judged under
  `<model> (per book)`, by the same judges, with their own MQM score. The dry run counts that judging too.

## Reusing earlier results

`--reuse RESULTS.json` takes a segment's answer from an earlier run only when the model label, the producer as
served, the prompt revision and digest, the decoding settings (batching bounds aside), the request text and the
glossary are the same, and the earlier answer was `translated` with the strict check passed. Anything else is sent
again. Reused segments are marked in the report, scored again against the current references and glossary
checks, and judged like the others. Version 2 reports record each request's SHA-256; for a version 1 report, the
corpus is read back from git at the report's commit and accepted only when its SHA-256 matches the report.

## What a report records

- **Configuration:** date (UTC), run id, mode, corpus id and SHA-256, the segments run, price table version, cost
  cap, network policy, segment timeout, harness revision, Ayvu version and commit.
- **Per model:** the producer identity as served (for Ollama, the model's digest), the adapter, the prompt
  revision and digest, the decoding settings (such as the effort), the price, and the consent.
- **Per judge:** the same identity, the review prompt revision and digest, the price table version, its cap and
  consent, and its tokens and cost.
- **Quality (MQM) first**, then the summary: strict check, glossary, European Portuguese markers, chrF++, latency,
  tokens and cost (new and reused), then the per-book pass and the per-segment results with each judge's finding.
  An unknown cost is `unknown`, never zero.

Each segment goes through Ayvu's own text stages, as a book's paragraph does: inline markup becomes tag tokens,
code, URLs and identifiers are protected, and a provider that breaks protected content is recovered around it. No
cache is used, so every segment that is not reused is really sent.

## The corpus

`corpus/manifest.json` holds 36 English segments for translation into Brazilian Portuguese: prose, dialogue,
long paragraphs, technical text with code and URLs, and inline markup. `corpus/terms.json` is a small Ayvu
glossary, given to every model and judge as Ayvu gives a glossary; some segments list required and forbidden
terms to check.

- **Public domain:** 18 short prose and dialogue excerpts and 6 long paragraphs (about 115 to 160 words, with
  dialogue and recurring names) of works whose authors died before 1956, which are in the public domain in Brazil
  (life plus 70 years) and in the United States. Each names its title, author, the author's death year and the
  source URL. No licence or trademark text of any distributor is included.
- **Project-authored:** the technical and markup segments were written for this corpus and are covered by the
  project's licence.
- **References:** 10 segments have a Brazilian Portuguese reference translation, reviewed by the owner on
  2026-11-23; a reference marked `draft` makes the report call chrF++ provisional. The paragraphs have none: MQM
  needs no reference.

## Reports

Reports go to `benchmarks/reports/<date>-<run id>.md` and `.json`. They hold corpus text and outputs, never a
credential. Reports of real runs are committed by the maintainer; rehearsal reports (`*-fake.*`) and the blind
review files (`*-blind.csv`, `*-blind-key.json`) are ignored by git.
