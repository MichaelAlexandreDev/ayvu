# Provider evaluation harness

This harness compares LibreTranslate with LLM providers and models on one small corpus, in quality, safety,
glossary adherence, latency and cost ([#378](https://github.com/MichaelAlexandreDev/ayvu/issues/378)). It
writes a Markdown report and a JSON file with every per-segment result. A decision record about the
recommended defaults is a separate step that uses these reports.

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
| `--dry-run` | Estimates calls, tokens and cost per model with Ayvu's dry-run estimator and the dated price table. Sends nothing and needs no server, key or consent. |
| `--fake` | Rehearses the whole run with fake models that echo the source, through Ayvu's real LLM core and cost meter. Contacts no provider; the report is named `*-fake.md` and says it is not a measurement. |
| `--real` | Uses Ayvu's real provider adapters, prepared by the CLI's own composition (`ayvu.composition.cli.run_translation_preflight`), under Ayvu's network policy and remote consent. |

Without one of these flags nothing runs.

### Dry run first

Always run `--dry-run` with the exact model list before a paid run, and read the estimate. It prints the
estimated cost and the worst case: the full output allowance of every call, which is what a cost cap reserves.

```bash
uv run python benchmarks/run_eval.py --dry-run --max-cost 0.50 \
  --models libretranslate:my-label ollama:qwen3:8b ollama:llama3.2:3b \
  anthropic:claude-haiku-5-5 anthropic:claude-sonnet-5-5 openai:gpt-6-luna openai:gpt-6.2-sol
```

### A free local run

Start LibreTranslate (with English and Portuguese) on port 5000 and Ollama with the models installed, then:

```bash
uv run python benchmarks/run_eval.py --real \
  --models libretranslate:my-label ollama:qwen3:8b ollama:llama3.2:3b
```

`--libretranslate-url` and `--ollama-url` change the addresses; the default network policy allows only loopback.

### A paid run

A remote provider needs three things, checked in this order before any corpus text leaves the machine:

1. `--network-policy remote`: only HTTPS to the hosts the provider's adapter declares.
2. The key in the provider's standard environment variable (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`), read by
   Ayvu's adapter as an opaque reference. The harness never reads, prints or stores it.
3. `--consent-remote PROVIDER`, once per remote provider: your agreement that the corpus goes to that provider.
   It is the developer mode's explicit answer to Ayvu's egress consent notice. The harness has no project, so
   the consent is not recorded anywhere; the report states when it was given and for which notice version.

```bash
uv run python benchmarks/run_eval.py --real --max-cost 0.50 --network-policy remote \
  --consent-remote anthropic --consent-remote openai \
  --models libretranslate:my-label ollama:qwen3:8b ollama:llama3.2:3b \
  anthropic:claude-haiku-5-5 anthropic:claude-sonnet-5-5 openai:gpt-6-luna openai:gpt-6.2-sol
```

Every model is prepared before any segment is sent: an unknown price under `--max-cost`, a refused network
policy, a missing key or a missing consent stops the whole run with nothing translated.

### The cost cap

`--max-cost USD` caps each model run with Ayvu's own meter (`--max-cost` of `ayvu translate`): before each call
the LLM core reserves the call's worst case, and a call that would pass the cap is never sent. The model then
stops cleanly, its remaining segments are marked `not_run`, and the report says where it stopped. A cap on a
model without a known price is refused before anything is sent. Local providers cost nothing.

`--effort` sets the reasoning effort of the remote models (`low` by default, as in Ayvu).

## What a report records

- **Configuration:** date (UTC), run id, mode, corpus id and SHA-256, price table version, cost cap, network
  policy, harness revision, Ayvu version and commit.
- **Per model:** the producer identity as served (for Ollama, the model's digest), the adapter, the prompt
  revision and digest, the decoding settings (such as the effort), the price, and the consent.
- **Summary:** segments translated; Ayvu's strict result check on the provider's first answer; chrF++ against the
  references; glossary adherence on the provider's output and after Ayvu's glossary step; latency p50 and p95 per
  segment; total wall time; tokens in and out; cost. An unknown cost is `unknown`, never zero.
- **Per segment:** status, failure code, strict check, chrF++, glossary checks, calls, latency, tokens, cost and
  the output.

Each segment goes through Ayvu's own text stages, as a book's paragraph does: inline markup becomes tag tokens,
code, URLs and identifiers are protected, and a provider that breaks protected content is recovered around it.
No cache is used, so every segment is really sent. chrF++ (character 6-grams, word bigrams, beta 2) is
implemented in `harness/chrf.py` and pinned against sacrebleu 2.6.0 in the tests; it covers only translated
segments with a reference.

## The corpus

`corpus/manifest.json` holds 30 short English segments for translation into Brazilian Portuguese: prose and
dialogue, technical text with code and URLs, and inline markup. `corpus/terms.json` is a small Ayvu glossary,
given to every model as Ayvu gives a glossary; some segments list required and forbidden terms to check.

- **Public domain:** 18 prose and dialogue excerpts of works whose authors died before 1956, which are in the
  public domain in Brazil (life plus 70 years) and in the United States. Each names its title, author, the
  author's death year and the source URL. No licence or trademark text of any distributor is included.
- **Project-authored:** the technical and markup segments were written for this corpus and are covered by the
  project's licence.
- **References:** 10 segments have a Brazilian Portuguese reference translation. The owner reviewed them on
  2026-11-23 and each is marked `reviewed`; a reference marked `draft` makes the report call chrF++ provisional.

## Reports

Reports go to `benchmarks/reports/<date>-<run id>.md` and `.json`. They hold corpus text and outputs, never a
credential. Reports of real runs are committed by the maintainer; rehearsal reports (`*-fake.*`) are ignored by git.
