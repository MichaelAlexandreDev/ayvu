# Translating with OpenAI

Ayvu can translate a book with an OpenAI model through the Responses API. Unlike LibreTranslate and Ollama,
**this sends the book's visible text, and your glossary terms, to OpenAI's servers**, so it needs your
explicit consent, an API key, and the `remote` network policy. Everything else about a run is as it always
was: the original EPUB is never changed, markup and structure are preserved, and every translated segment is
cached.

## Set it up

1. Put your API key in the environment of the shell that runs Ayvu. Ayvu reads only `OPENAI_API_KEY`; it never
   saves the key, prints it, or writes it to the configuration, the cache, reports or logs, and it ignores
   `OPENAI_BASE_URL`, `OPENAI_ORG_ID`, `OPENAI_PROJECT_ID` and every other OpenAI variable.

   ```bash
   export OPENAI_API_KEY=...   # your key
   ```

2. Name the model in `config.json`. There is no default model: you choose one.

   ```json
   {"translator_models": {"openai": "gpt-6.2-sol"}}
   ```

3. Translate with the remote policy, which is never the default:

   ```bash
   ayvu translate book.epub --translator openai --network-policy remote
   ```

The first run of a project asks, in plain words, whether to send the text to OpenAI, shows OpenAI's retention
claim and records your answer in the project. In developer mode there is no question: pass `--consent-remote`.
See [network policy](network-policy.md). Ayvu reaches only `api.openai.com` over HTTPS, ignores proxy
environment variables, and follows no redirect to another host. Previews and `--cache-only` are not available
with a remote provider, and it runs with one worker. Ayvu uses no OpenAI SDK, so nothing retries or redirects
a request behind its back.

## Models and prices

The price table is dated **2026-11-21**, in US dollars per million tokens, for prompts up to 272,000 input
tokens:

| Model | Input | Output | Cached input read |
| --- | --- | --- | --- |
| `gpt-6.2-astra` | 8 | 40 | 0.40 |
| `gpt-6-astra` | 10 | 50 | 1 |
| `gpt-6.2-sol` | 2 | 10 | 0.10 |
| `gpt-6.1-sol` | 2 | 10 | 0.10 |
| `gpt-6-sol` | 2 | 10 | 0.20 |
| `gpt-6.1-terra` | 1 | 5 | 0.05 |
| `gpt-6-luna` | 0.10 | 0.50 | 0.01 |

Above 272,000 input tokens the prices double; the pieces Ayvu sends are far smaller. Codex models are made
for code and are not documented for translation. Any other model, such as a GPT-5.x one, works once you put
its price under `prices.openai.<model>` in `config.json` (see [usage, cost and the cost cap](usage-and-cost.md)):
a model that is not in the table has no price, and `--max-cost` refuses it.

OpenAI answers with the model that served the request. Ayvu accepts the name you configured, a dated snapshot
of it (`gpt-6.2-sol` answered as `gpt-6.2-sol-2026-06-01`) or the canonical id the model check read, and
rejects anything else, because the producer changed. A dated name you configured is accepted only as exactly
that. The name you configured stays the label of the run and of its cache identity, so an alias that later
points to a new snapshot keeps reusing the old cache entries: prefer a dated model id when that matters.

At the start of a real run, after you consented, Ayvu asks OpenAI about the model (`GET /v1/models/<id>`,
which sends only the key and the id). An unknown model, a rejected key or a model past its shutdown date stops
the run before any text is sent. The API states no limits, so Ayvu keeps its own: 8,192 output tokens per
request (reasoning tokens count against them).

## Effort

OpenAI models reason before they answer, and the reasoning is billed as output. Ayvu asks for `low` effort by
default. Change it in `config.json`:

```json
{"translator_settings": {"openai": {"effort": "medium"}}}
```

Valid values are `low`, `medium`, `high`, `xhigh` and `max`; `none` and `minimal` are refused because several
models do not accept them. The effort and the API are part of the cache identity: a different effort
translates again instead of reusing the cache. Ayvu sends no `temperature` or `top_p`.

## Nothing is stored, and no prompt cache

Ayvu sends `store: false`, so OpenAI keeps no response as application state, and `prompt_cache_options` in
explicit mode with no breakpoint, so no prompt is cached and no cache write is billed. If a count says cached
or cache-written tokens anyway, cached reads are priced as cached input and the rest, writes included, as
ordinary input.

## Cost, `--max-cost` and the estimate

Every request is counted and priced from the table; the report shows tokens and cost. Reasoning tokens are
inside the output tokens. `--max-cost <USD>` (a root option, see [usage, cost and the cost
cap](usage-and-cost.md)) stops before a call whose worst case would pass the cap.

`--dry-run` estimates tokens and cost, labelled approximate, and normally sends nothing. Counting exactly needs the
provider, and that sends text, so Ayvu does it only when the book's project already has your recorded consent
for OpenAI, the key is set and `--network-policy remote` is given; then it asks
`/v1/responses/input_tokens` and labels the estimate as counted. A dry run never asks for consent and never
makes the model check. A failed count falls back to the approximation. When text was sent to count, the
report says so, with the host and the number of requests.

## Privacy and retention

OpenAI's data controls page of 2026-11-21 says abuse-monitoring logs are kept up to 30 days, and that API data
is not used for training by default. Zero data retention needs OpenAI's prior approval. Ayvu repeats the claim
in the consent question, the plan and the report; it is not a guarantee Ayvu enforces.

## Refusals, truncation and limits

- A refusal part, or an answer stopped by the content filter, fails that piece without a retry, and Ayvu keeps
  no text of it.
- A cut-off answer (`max_output_tokens`) is retried in smaller pieces; a single piece that still does not fit
  fails.
- An answer for one text that cannot be used (a protected marker lost or reordered, an empty or broken
  answer) is asked again, whole, up to three times; only if none can be used does the job stop. A text is never
  translated in pieces without its sentence, and the model sees names and acronyms as written (see
  [protected terms](glossary.md#protected-terms)).
- A 429 with `Retry-After`, a `slow_down` and a 500 or 503 are waited out or retried by the core; 400 and 404
  are permanent. A rejected key (401, 403) and a 429 for no credit or a reached spend or usage limit stop the
  job without a retry, and no message quotes the key.

## Not supported yet

- **Prompt caching, the Batches API and flex processing.** Planned as a separate change.
- **Evaluating OpenAI models with the evaluation harness.** It arrives with the AI-04 issue.
- Resuming a remote job; the original model must be started again.
