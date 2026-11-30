# Translating with Claude

Ayvu can translate a book with a Claude model through Anthropic's Messages API. Unlike LibreTranslate and
Ollama, **this sends the book's visible text, and your glossary terms, to Anthropic's servers**, so it needs
your explicit consent, an API key, and the `remote` network policy. Everything else about a run is as it
always was: the original EPUB is never changed, markup and structure are preserved, and every translated
segment is cached.

## Set it up

1. Put your API key in the environment of the shell that runs Ayvu. Ayvu reads only `ANTHROPIC_API_KEY`; it
   never saves the key, prints it, or writes it to the configuration, the cache, reports or logs, and it
   ignores `ANTHROPIC_BASE_URL` and the Claude CLI's login profile.

   ```bash
   export ANTHROPIC_API_KEY=...   # your key
   ```

2. Name the model in `config.json`. There is no default model: you choose one.

   ```json
   {"translator_models": {"anthropic": "claude-sonnet-5-5"}}
   ```

3. Translate with the remote policy, which is never the default:

   ```bash
   ayvu translate book.epub --translator anthropic --network-policy remote
   ```

The first run of a project asks, in plain words, whether to send the text to Anthropic, shows Anthropic's
retention claim and records your answer in the project. In developer mode there is no question: pass
`--consent-remote`. See [network policy](network-policy.md). Ayvu reaches only `api.anthropic.com` over
HTTPS, ignores proxy environment variables, and follows no redirect to another host. Previews and
`--cache-only` are not available with a remote provider, and it runs with one worker.

## Models and prices

The price table is dated **2026-11-21**, in US dollars per million tokens:

| Model | Input | Output | Cached input read |
| --- | --- | --- | --- |
| `claude-opus-5-5` | 4 | 20 | 0.20 |
| `claude-sonnet-5-5` | 2 | 10 | 0.10 |
| `claude-haiku-5-5` | 0.10 | 0.50 | 0.01 |

Haiku charges 0.50 / 2.50 for prompts above 100,000 tokens; the pieces Ayvu sends are far smaller. Prices
change: put your own under `prices.anthropic.<model>` in `config.json` (see
[usage, cost and the cost cap](usage-and-cost.md)). A model that is not in the table has no price, and
`--max-cost` refuses it. Anthropic answers with the model that served the request; if it is not the model
you named, or than the canonical id the model check read for it (an alias is answered with its canonical id),
Ayvu rejects the result, because the producer changed. The name you configured stays the label of the run and
of its cache identity, so an alias that later points to a new model keeps reusing the old cache entries: prefer
a dated model id when that matters.

At the start of a real run, after you consented, Ayvu asks Anthropic about the model (`GET /v1/models/<id>`,
which sends only the key and the id). An unknown model or a rejected key stops the run before any text is
sent, and the limits the answer states can only lower the request's output allowance and batch size.

## Effort

Claude models think before they answer, and the thinking is billed as output. Ayvu asks for `low` effort by
default. Change it in `config.json`:

```json
{"translator_settings": {"anthropic": {"effort": "medium"}}}
```

Valid values are `low`, `medium`, `high`, `xhigh` and `max`. The effort and the API version are part of the
cache identity: a different effort translates again instead of reusing the cache. Ayvu sends no
`temperature`, `top_p` or `top_k`, which the API refuses.

## Cost, `--max-cost` and the estimate

Every request is counted and priced from the table; the report shows tokens and cost. A cache write is
billed as ordinary input and a cache read as cached input. `--max-cost <USD>` (a root option, see
[usage, cost and the cost cap](usage-and-cost.md)) stops before a call whose worst case would pass the cap.

`--dry-run` estimates tokens and cost, labelled approximate, and normally sends nothing. Counting exactly needs the
provider, and that sends text, so Ayvu does it only when the book's project already has your recorded
consent for Anthropic, the key is set and `--network-policy remote` is given; then it asks
`/v1/messages/count_tokens` and labels the estimate as counted. A dry run never asks for consent and never
makes the model check. A failed count falls back to the approximation. When text was sent to count, the
report says so, with the host and the number of requests.

## Privacy and retention

Anthropic's privacy page of 2026-07-01 says inputs and outputs are deleted within 30 days, and that content
flagged under its usage policy may be kept up to 2 years. Ayvu repeats that claim in the consent question,
the plan and the report; it is not a guarantee Ayvu enforces.

## Refusals, truncation and limits

- A refusal (`stop_reason: refusal`) fails that piece without a retry, and Ayvu keeps no text of it.
- A cut-off answer is retried in smaller pieces; a single piece that still does not fit fails.
- An answer for one text that cannot be used (a protected marker lost or reordered, an empty or broken
  answer) is asked again, whole, up to three times; only if none can be used does the job stop. A text is never
  translated in pieces without its sentence, and the model sees names and acronyms as written (see
  [protected terms](glossary.md#protected-terms)).
- A 429 with `retry-after` is waited out; a 500 or 529 is a transient failure; 400, 404 and 413 are
  permanent. A rejected key (401, 403), a billing problem (402) and a monthly spend limit
  (`enforced_spend_limit_reached`) stop the job without a retry, and no message quotes the key.

## Not supported yet

- **Prompt caching and the Batches API.** Ayvu sends no `cache_control`; this is planned as a separate change.
- **Refusal fallback to another model.** Ayvu never sends the `fallbacks` parameter and has no flag for it.
- Resuming a remote job; the original model must be started again.
