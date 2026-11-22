# OpenAI provider

The second remote model provider ([#382](https://github.com/MichaelAlexandreDev/ayvu/issues/382)). It follows
the [remote provider contract](providers-remote.md) on the [LLM core](providers.md#llm-core), as
[Anthropic](providers-anthropic.md) does: the adapter only maps one `ModelRequest` to one Responses API call
and back. The user-facing page is [Translating with OpenAI](../../guide/openai.md).

## Modules

| Module | Layer | Responsibility |
| --- | --- | --- |
| `ayvu.providers.openai.adapter` | Provider | `OpenAiAdapter`: `ADAPTER_ID`, `BASE_URL`, `ALLOWED_HOSTS = ("api.openai.com",)`, `CREDENTIAL_ENV = "OPENAI_API_KEY"`, the dated `RETENTION_CLAIM`, the producer, the capability snapshot, `llm_settings`, `verify` (with an injectable clock) and `token_counter` |
| `ayvu.providers.openai.model` | Provider | `OpenAiModel` (`ModelPort`), `verify_model` (`GET /v1/models/{id}`) and `OpenAiTokenCounter` (`POST /v1/responses/input_tokens`), over `RemoteHttpClient` |
| `ayvu.providers.openai.wire` | Provider | The request bodies, the strict reading of an answer and the HTTP failure classification |
| `ayvu.providers.llm.schema` | Application | `strict_schema`, shared with Anthropic: the core's answer schema, copied without numeric and length constraints |

The core's schema already has `additionalProperties: false` on every object, every property in `required` and an
object at the root, which OpenAI's strict mode needs, so no OpenAI-only transformation exists.

## Request

`POST /v1/responses` with `model`, `instructions` (the core's system prompt), `input` (the core's user JSON, a
plain string), `max_output_tokens` (the run's decoding setting, at least 16), `text.format = {type: json_schema,
name: ayvu_translations, schema, strict: true}`, `reasoning = {effort}`, `store: false` and
`prompt_cache_options = {mode: "explicit"}` with no breakpoint, so nothing is stored, cached or written to a
cache. Never sent: `temperature`, `top_p`, `tools`, `previous_response_id`, `background`, `stream`,
`prompt_cache_key`, `service_tier` or `truncation`. Headers: `Authorization: Bearer <key>` (revealed from the
opaque credential only when a request is built, and sent only to the authorized host), `content-type` and
`accept: application/json`. No `OpenAI-Organization` or `OpenAI-Project` header, and no environment variable
besides `OPENAI_API_KEY` is read. Retries stay with the core (429 waits, per-unit retries) and the client's
configured connection and 5xx delays.

## Answer and failures

- `status` and the content part types are read before any text: a `refusal` part, or `incomplete` with
  `content_filter`, is the core's refusal (no retry, no text kept); `incomplete` with `max_output_tokens` is
  `LENGTH`; `completed` carries the concatenated `output_text` parts (`reasoning` items are ignored); anything
  else is `malformed_response`.
- The answer's `model` must equal the requested name, `<name>-YYYY-MM-DD` (a dated snapshot; strict pattern,
  and not when the requested name is itself dated), or the canonical id `verify` read, or the result is rejected
  as `plan_invalidated` with its tokens unknown. The producer identity keeps the requested name.
- Usage: `usage.input_tokens` already holds the cached and cache-written tokens, so the core's input is
  `input_tokens - cached_tokens` (written tokens are billed at the input rate) and cached input is
  `cached_tokens`; `output_tokens` holds the reasoning tokens. A count with more cached than input is unknown.
- HTTP: 429 with `Retry-After`, `slow_down`, 500 and 503 are the core's wait or transient failures; 400 and 404
  are `provider_rejected`; 401 and 403 are `provider_unauthorized`; a 429 whose `error.code` is
  `credit_balance_exhausted`, `organization_spend_limit_exceeded`, `project_spend_limit_exceeded` or
  `organization_usage_limit_exceeded` is the permanent `provider_spend_limit_reached`. A body is read only for
  that code and never quoted.

## Identity

The decoding settings use `sampling=False`, so `decoding_temperature` is not in this adapter's identity, and add
`openai_effort` and `openai_api`. Other providers' identities are unchanged. The producer is `openai` with
`declared:<model id>`, which is why a declared label may now hold a dot (`provenance.declared_model`).

## Model check and exact count

After consent and the book checks, `verify` calls `GET /v1/models/{id}` once: `model_not_found` (404),
`credential_rejected` (401, 403) and `model_shut_down` (a `shutdown_date` before the adapter's clock, injected
for tests) stop the run before any text is sent. The API states no limits, so the adapter's defaults stay. A dry
run never calls it. `input_tokens` implements the `TokenCounter` port with the request's own fields and sends
text, so composition builds it only when some project of the EPUB records consent to the current text version;
after one failure it stops asking and the estimate stays approximate.

## Prices

`providers.prices` lists seven GPT-6 models, dated 2026-11-21 (input, output, cached input; USD per million
tokens, up to 272,000 input tokens): `gpt-6.2-astra` 8 / 40 / 0.40, `gpt-6-astra` 10 / 50 / 1, `gpt-6.2-sol`
and `gpt-6.1-sol` 2 / 10 / 0.10, `gpt-6-sol` 2 / 10 / 0.20, `gpt-6.1-terra` 1 / 5 / 0.05 and `gpt-6-luna`
0.10 / 0.50 / 0.01. The doubling above 272,000 tokens is not modelled. Other models use `prices.openai.<model>`.

## Enforced contracts

`tests/providers/openai/`, `tests/providers/llm/test_schema.py`, `tests/providers/test_translator_settings.py`,
`tests/providers/test_prices.py`, `tests/interfaces/cli/test_cli_openai.py` and
`tests/interfaces/cli/test_cli_openai_dry_run.py`, with the fake server of `tests/support/openai_fakes.py`. No
real request is ever made and no OpenAI SDK is installed.
