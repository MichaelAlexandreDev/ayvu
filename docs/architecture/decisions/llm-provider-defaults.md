# ADR: Recommended translator per use case

Status: Accepted
Decision-Date: `2026-11-23`
Owners: Project maintainer (acceptance); Providers
Issue: [#378 — Evaluate LLM providers against LibreTranslate](https://github.com/MichaelAlexandreDev/ayvu/issues/378)

Decision: part of the AI providers series ([#100](https://github.com/MichaelAlexandreDev/ayvu/issues/100)). It
builds on the [LLM prompt and batching contract](llm-prompt-batching.md) and on the
[provider capabilities](provider-capabilities.md).

## Acceptance record

Accepted on 2026-11-30 by the repository owner, through explicit approval in the development session
(translated quotation: "yes", answering the recommendation to accept this record). A real run on 2026-11-30 agreed with the
3B rule: `llama3.2:3b` dropped protected markers in the automatic-tuning probe.

## Context

Ayvu translates with LibreTranslate, with Ollama models and with the remote Anthropic and OpenAI models. The
provider evaluation measured them on one corpus, English to Brazilian Portuguese. It recorded MQM quality
judged across providers, the strict structure check, glossary adherence, latency and cost. The maintainer also
gave a blind review. The results are in the
[summary of 2026-11-23](../../../benchmarks/reports/2026-11-23-summary.md).

What the numbers support:

- **The paid tiers.** The four paid models score 0.14 to 1.13 MQM per 100 words, with structure and glossary
  intact. LibreTranslate scores 4.96: its first answer failed the strict check on 39% of the segments, and it
  loses sentences.
- **The cheap tier is close.** Claude Haiku 5.5 and gpt-6-luna come within the judges' own variance of the
  intermediate tier (Claude Sonnet 5.5 and gpt-6.2-sol), at about one twentieth of the price.
- **Batching.** Batching per chapter did not lower quality and cut cost by a third to a half; it is the default
  since #410. With batches, a 100,000-word book would cost about US$ 0.12 with gpt-6-luna and US$ 0.27 with
  Claude Haiku 5.5. These are extrapolations from the corpus, not measurements of a book.
- **Small local models.** `llama3.2:3b` is worse than LibreTranslate. `qwen3:8b` is accurate but took about 100
  seconds per segment on a laptop without a GPU.
- **The judge's limit.** The MQM judge agrees with the maintainer on clear errors but not on style (33% overall).
  When both translations are correct, the reader's taste decides.

## Decision

| Use case | Recommended translator | Why |
| --- | --- | --- |
| Free, offline, everything on the machine | LibreTranslate (the default) | It is fast and private, and Ayvu's recovery keeps structure. Quality is good enough for a first read, not for a finished translation. |
| Free with a capable GPU | An 8B-class Ollama model such as `qwen3:8b` | Accurate, but practical only where a segment takes seconds, not minutes. Models of 3B and smaller are not recommended. |
| Best value with a remote model | gpt-6-luna or Claude Haiku 5.5, batched | Near the intermediate tier's quality for cents per book. |
| Literary work where every sentence matters | Claude Sonnet 5.5 or gpt-6.2-sol | Fewest errors, at about twenty times the cost of the cheap tier. |
| AI review (`ayvu review ai`) | A model of another provider than the translator | A model never reviews its own provider's output, which is the setup the evaluation measured. |

Further rules:

- **Batching.** LLM translation batches per chapter by default (#410). `--no-batch` stays for diagnosis and for
  providers that misbehave with batches.
- **The judge's role.** The MQM judge and the AI review are error filters. They do not choose a style. Style
  belongs to the reader, which is the next design (a book profile and a chosen style, with errors filtered out).
- **No default model.** Ayvu still chooses no remote model by default. Remote use stays explicit, consented and
  labelled, and this record only shapes what the documentation and the guided menu recommend.

## Consequences

- The guide recommends a translator per use case from this table, and the guided menu can offer the same
  choices.
- These recommendations are dated: prices and models change. A new evaluation run with the harness
  (`benchmarks/`) is the way to revise them.
- The recommendation is for English to Brazilian Portuguese only. Other pairs need their own runs.

## Limits

The corpus is 36 segments, and each judge reports one finding per segment. Because judging is cross-provider,
the Claude and GPT rows were scored by different judges, and their order within a tier is not significant.
