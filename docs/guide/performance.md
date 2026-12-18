# Performance and request control

## Performance profiles

`translate` accepts `--performance-profile` to apply an execution preset:

```bash
uv run ayvu translate book.epub --target pt --performance-profile low
uv run ayvu translate book.epub --target pt --performance-profile high
```

| Profile | Recommended for | Settings |
| --- | --- | --- |
| `low` | Weak machines or an unstable server | `workers=1`, `requests_per_second=1`, `chunk_limit=1500`, more patient retries |
| `standard` | Safe default | `workers=1`, no rate limit, `chunk_limit=3000`, default retries |
| `high` | A stable machine and server | `workers=4`, no rate limit, `chunk_limit=4000`, default retries |
| `auto` | Opt-in synthetic benchmark of a local translator | Workers, rate and retries of `low`, `standard` or `high`, bounded by the provider worker ceiling; the `standard` chunk limit |
| `custom` | Manual tuning through flags | Starts from `standard` and applies the overrides you pass |

`standard` is the default when `--performance-profile` is not given. Stronger settings, such as `high`,
are always opt-in. Explicit flags still win over the profile: for example,
`--performance-profile high --workers 2` uses the rest of `high` but limits the workers to 2.

`high` is currently incompatible with `--translation-memory`, which needs `--workers 1` in this version.

## Automatic tuning

```bash
uv run ayvu translate book.epub --target pt --performance-profile auto
```

Before translation, `auto` measures only a loopback LibreTranslate or Ollama through the same
network policy and clients as translation. Remote or paid providers, non-loopback URLs,
`--network-policy none` and `--cache-only` are refused before any request; select `standard`
for those runs. `--dry-run` sends nothing and the plan says tuning would happen when translating.
Lite retains its fixed `low` preset; `auto` belongs to the existing performance-profile selection
feature available to the CLI and the extended editions.

The benchmark sends a fixed English passage, four repetitions of:

> The morning light reached the quiet garden. A traveller opened the wooden gate and watched
> the leaves move in the wind. Near the path, a small bird rested beside a bowl of water.
> The traveller sat down, listened to the distant river, and waited for a friend to arrive.

It appends `__AYVU_TAG_0__sample__AYVU_TAG_1__ __AYVU_PROTECTED_0__` to check structural preservation.
The language pair is the requested pair (or the first book's metadata in a batch). The English
passage stays fixed even for another source language: this measures transport and structural
reliability, not translation quality. With Ollama, the usual translation prompt and JSON schema
wrap that synthetic text; no book text, glossary, work profile or reader note is included.
Results are discarded: no translation-cache row, translation provenance or persisted tuning profile.

LibreTranslate runs three sequential probes, then one wave of 2 and one of 4 concurrent probes, stopping at
the provider's current worker ceiling. Ollama runs one probe and chooses `low` or `standard`.
Translation memory also limits both measurement and automatic selection to 1 worker. A single
benchmark runs per command, before any book in a batch. Explicit flags override the chosen preset,
including its workers, rate, chunks and retries; existing provider and memory refusals still apply.
Without `--chunk-limit`, `auto` keeps the `standard` chunk limit whatever preset it chooses.

The LibreTranslate benchmark measures median and maximum latency, failed results and successful requests per second.
It stops at the first failed level or level without a qualifying improvement. Any timeout, 429, 5xx,
invalid result, exhausted budget or sequential median latency of at least the `standard` maximum retry
backoff (currently 8 seconds) selects `low`. The plan tells a timeout apart from a
failure: each probe gets at most half of the remaining budget (10 seconds for the first one).
Ollama model-loading timeouts have their own reason, described below. Otherwise it starts at `standard` and accepts each next
worker level only with at least 30% more throughput and maximum latency at most three times the
sequential maximum. Accepted parallel levels use the `high` operational settings with the measured worker count,
including 2 when 4 is slower. The plan shows the choice, the reason and the throughput ratio.

With Ollama, after discovery, one `POST /api/chat` loads the resolved model before measurement.
Its exact body is `{"model": "<resolved model name>", "messages": [], "stream": false}`:
`model` selects the installed model, empty `messages` loads without generating text, and `stream: false`
uses the client's ordinary JSON response. No `keep_alive` is sent; Ollama's default applies.
Loading has its own 120-second admission budget (at most 60 seconds each for connect/read), independent
of `--timeout`. This allows disk loading and runtime preparation for local 3B–8B models without
charging that work to translation latency. It is a conservative allowance, not a measured loading guarantee.
A loading timeout selects `low` with "o modelo demorou demais para carregar"; other loading failures
use the ordinary benchmark-failure reason. After successful loading, the plan says
"modelo carregado antes da medição". One synthetic probe then waits up to 180 seconds for its
answer, whatever `--timeout` says: on a common laptop, `llama3.2:3b` took about 30 seconds and
`qwen3:8b` about 140. A successful probe keeps `standard` and the plan reports its measured seconds;
a timeout selects `low` with the slow-translator reason, and an invalid result or other failure
selects `low` with the failure reason.
Loading time never enters the measured levels. LibreTranslate has no loading step.

A shared admission budget covers at most 12 HTTP requests, including discovery, model loading and
pivot hops. Discovery retains its initial 20-second deadline; Ollama loading has the separate limit
above, then its single probe has the separate 180-second limit. LibreTranslate keeps its shared 20-second deadline. Benchmark transport retries and Ollama's 429 retries are disabled so failures stay visible.
A shared explicit rate limit still applies. Each admitted call's connect/read timeout is reduced to
fit the remaining budget; no new call starts after exhaustion and every started worker is joined.
As with the existing synchronous clients, a timeout bounds network waits rather than forcibly
interrupting an arbitrary blocking system call. Explicit translation timeouts and retries are unaffected.

`auto` never changes cache identity. The chunk limit is part of it, because segmentation can change
output, so `auto` keeps the `standard` chunk limit: a measurement that picks `low` one day and `high`
the next must not translate the book again. Workers, request rate and retries are operational. An
`auto` run therefore reuses the translations of a `standard` run with the same chunk limit.

## Request control

By default, Ayvu does not limit the request rate to the local translator. For weaker or unstable servers,
use `--requests-per-second` to limit how many HTTP calls may start per second:

```bash
uv run ayvu translate book.epub \
  --target pt \
  --url http://localhost:5000 \
  --requests-per-second 2
```

`--retries` controls retries. Connection failures, timeouts, HTTP `429` and HTTP `5xx` can be retried. The
delay between attempts uses exponential backoff: it starts at `--retry-backoff` seconds (`0.5` by
default) and is capped by `--retry-backoff-max` (`8.0` by default).

```bash
uv run ayvu translate book.epub \
  --target pt \
  --retries 4 \
  --retry-backoff 1 \
  --retry-backoff-max 10
```

`test-translator` sends the text `Hello world` to the server. Opting into
`translate --performance-profile auto` also sends the fixed synthetic passage described below. In developer mode, errors from `test-translator`, `languages` and the
initial check show a code, such as `provider_timeout`, instead of the server's message, which could
contain the URL or part of the response.

The same options exist in `test-translator` and `languages`, so you can test the server with the controls
the translation will use.

## Parallel workers

To process several of the EPUB's internal documents in parallel, use `--workers`. The default,
`--workers 1`, keeps the conservative sequential run. With more than one worker:

- each worker has its own translator and its own SQLite connection;
- results are applied in the chapters' original order, so the EPUB, the report and the review CSV keep
  the book's order;
- a `--requests-per-second` limit is shared by all the workers.

The translation plan shows `Workers`, `Rate limit` and `Retry policy` before starting. In a parallel run,
the chapter progress bar also says that progress is reported in EPUB order.

```bash
uv run ayvu translate book.epub \
  --target pt \
  --workers 2 \
  --requests-per-second 2
```

With a model label, the rich runtime also runs online translation and `--cache-only` with several
workers; see [Model label, rich runtime and v2 cache](rich-runtime.md).
