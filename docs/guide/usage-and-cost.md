# Usage, cost and the cost cap

Ayvu counts what every translation request uses, prices it in US dollars and can stop a run before it
spends more than you allow. LibreTranslate and Ollama run on your computer and cost nothing; the cap and the
prices matter for paid model providers.

## What the report shows

After a translation or a resume, the terminal report and the Markdown report have a **Usage** section:

| Row | Meaning |
| --- | --- |
| Provider calls | Requests sent to the translator in this run; a batch counts once per text it carried |
| Characters sent | The characters of those requests |
| Tokens in / out / cached | What the model reported; `unknown` when it reported nothing, never a guessed zero |
| Cost (USD) | The cost of this run; `unknown` when the model has no known price |
| Cost per 1,000 words | The cost divided by the words of the text sent |
| Price table | The dated table that priced the run (`2026-11-21`), or `config.json` for your own price |
| Cost cap (USD) | With `--max-cost`: the cap, and what this run counted against it |
| Job total | On a resume: the calls and cost of the whole job, over the runs it continues |

LibreTranslate is not billed by tokens: it shows its characters, zero tokens and zero cost. Ollama shows the
tokens it reports, at zero cost. Each request is counted once, however many workers ran and however many
times the job was resumed; nothing is counted for text that came from the cache. Ayvu keeps only counts,
never text, in the book's project.

## Capping a run's cost

`--max-cost` goes before the command, like `--network-policy`, and applies to that one `translate` or
`resume`:

```bash
uv run ayvu --max-cost 2.50 translate book.epub --translator <provider>
uv run ayvu --max-cost 2.50 resume book.epub
```

Before each request Ayvu sets aside its worst case: the estimated input plus the most the model may answer
(its output allowance), at the model's price. A request whose worst case would pass the cap is not sent.
The job then ends as failed, publishes no EPUB and tells you how much it spent and what the cap was. What
was already translated stays in the cache, so `ayvu --max-cost <amount> resume book.epub` continues where
it stopped, with a new cap for that run.

Because the cap counts the worst case, a run may stop a little before reaching it. A model with no known
price cannot be capped: `--max-cost` is then refused before anything is sent. With a local provider the
price is zero and the cap never stops a run.

## Estimating before a run

`--dry-run` with Ollama or a remote provider estimates the run on this computer. It never asks for consent,
never translates and normally sends nothing. The one exception: when the book's project already has your
recorded consent for Anthropic or OpenAI, the key is set and `--network-policy remote` is given, the text is
sent to that provider only to count its tokens exactly. The report then says so, with the host and the number
of requests, instead of "Nothing was sent".

```bash
uv run ayvu translate book.epub --translator ollama --dry-run
```

The report shows the estimated calls, tokens and cost, labelled **approximate**, and the **worst case**,
which is what `--max-cost` would set aside. The estimate assumes nothing is cached yet and counts a repeated
text once. Tokens are approximated from characters, so a real run usually costs somewhat less than the
estimate and never more than the worst case. A LibreTranslate dry run is unchanged and shows no estimate.

## Batches: a chapter's texts per request

An LLM translator (Ollama, Claude, OpenAI) sends a chapter's texts in batches by default: up to 16 texts per
request, fewer when they would pass the request's token budget. The instructions are sent once per batch
instead of once per text, which cut the cost of a test book by a third to a half without lowering the judged
quality. Every text still passes the same checks and glossary, and is cached, recorded and priced on its own:
its usage row holds its share of the batch's tokens, so the shares of a batch add up to what the model
reported, and **Provider calls** counts one per text. A text that the cache or the translation memory already
serves is never sent. LibreTranslate is not affected.

The model sees a text's neighbours in a batch, so a batched translation can differ from one made alone: the
two are cached apart and never serve each other. Before each batch Ayvu checks for cancellation, and a batch's
answers are cached as each text is finished, so an interrupted run loses at most one batch; `resume` asks for
those texts again. The cost cap sets aside a batch's whole worst case; when it does not fit, the batch's texts
are sent one by one, each with its own worst case. A dry run estimates the batches a real run would send.

To send one text per request, as before batching, use the root option `--no-batch` for one run, or set
`translator_settings.<translator>.batch` to `"off"` in `config.json` (`"chapter"` is the default):

```bash
uv run ayvu --no-batch translate book.epub --translator ollama
```

```json
{"translator_settings": {"ollama": {"batch": "off"}, "anthropic": {"effort": "low", "batch": "off"}}}
```

A preview, and a run with a translation context, always send one text per request.

## Setting your own prices

The built-in table is dated and names its version in every report. To price a model yourself, add `prices`
to `config.json`, in US dollars per million tokens:

```json
{
  "prices": {
    "ollama": {"qwen2.5:7b": {"input": "0.10", "output": "0.40"}},
    "<provider>": {"*": {"input": "3", "output": "15", "cached_input": "0.30"}}
  }
}
```

`cached_input` is optional; `"*"` prices every model of a translator. A price you set wins over the table,
and the report says `config.json`. An invalid price stops the command with a message before any work.

## An AI review's usage

An [AI review](ai-review.md) is counted and capped apart from the translation it reviews. Its requests are
recorded with `operation = review` and its own job, its report has its own usage rows, and
`ayvu --max-cost <amount> ai-review ...` caps the review alone: at the cap it stops and writes nothing,
and the reviews already paid for stay in the cache. Its `--dry-run` estimates the review's tokens and cost
with zero requests.

## A work profile's usage

Writing a [work profile](work-profile.md) is one request, metered and capped on its own (`operation =
work_profile`): `ayvu perfil book.epub --generate --max-cost <amount>` refuses it before it is sent when its
worst case does not fit, and `--dry-run` estimates it with zero requests. Its report shows its tokens and cost;
it is not added to a translation job's totals. An approved profile travels with every translation request of the
book, so a dry run of the translation estimates those requests with it.

The [style samples](translation-style.md#the-samples) are metered and capped the same way, on their own
(`operation = style_samples`): six translations, their review, and at most one more translation and review for
each version with an error. `ayvu perfil book.epub --samples --dry-run` estimates them, and the worst case of
redoing every version, with zero requests. A dry run of a translation estimates its requests with the run's style.
