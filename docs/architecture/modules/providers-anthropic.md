# Anthropic provider

The first remote model provider ([#381](https://github.com/MichaelAlexandreDev/ayvu/issues/381)). It follows the
[remote provider contract](providers-remote.md) on the [LLM core](providers.md#llm-core): the adapter only maps one
`ModelRequest` to one Messages API call and back. The user-facing page is
[Translating with Claude](../../guide/claude.md).

## Modules

| Module | Layer | Responsibility |
| --- | --- | --- |
| `ayvu.providers.anthropic.adapter` | Provider | `AnthropicAdapter`: `ADAPTER_ID`, `BASE_URL`, `ALLOWED_HOSTS = ("api.anthropic.com",)`, `CREDENTIAL_ENV = "ANTHROPIC_API_KEY"`, the dated `RETENTION_CLAIM`, the producer, the capability snapshot, `llm_settings`, `verify` and `token_counter` |
| `ayvu.providers.anthropic.model` | Provider | `AnthropicModel` (`ModelPort`), `verify_model` (`GET /v1/models/{id}`) and `AnthropicTokenCounter` (`POST /v1/messages/count_tokens`), over `RemoteHttpClient` |
| `ayvu.providers.anthropic.wire` | Provider | The request bodies (with `messages_schema`: an `enum` under a type list becomes `anyOf`, which the API requires), the strict reading of an answer and the HTTP failure classification |
| `ayvu.providers.llm.schema` | Application | `strict_schema`, shared with other remote adapters: the core's answer schema, copied and shaped for structured outputs |
| `ayvu.providers.translator_settings` | Domain | The `translator_settings` values each translator accepts (`effort`: `low` to `max`, default `low`) |
| `ayvu.preferences.settings` | Domain | The `translator_settings` preference, validated through the module above |
| `ayvu.composition.builders.remote_count` | Composition | Builds the `TokenCounter` of a dry run only with a recorded consent, the key and the `remote` policy |

## Request

`POST /v1/messages` with `model`, `max_tokens` (the run's decoding setting, lowered by the model's stated limit),
`system`, one user message holding the core's JSON, and `output_config = {format: {type: json_schema, schema},
effort}`. The schema has `additionalProperties: false` on every object and no numeric or length constraint; the
core still validates the answer. Never sent: `temperature`, `top_p`, `top_k`, `thinking`, `cache_control`,
`fallbacks` or any `server-side-fallback` beta header. Headers: `x-api-key` (revealed from the opaque
credential only when a request is built, and sent only to the authorized host), `anthropic-version: 2026-10-21`
and `content-type: application/json`. Retries stay with the core (429 waits, per-unit retries) and the
client's configured connection and 5xx delays.

## Answer and failures

- `stop_reason` is read before any content: `refusal` is the core's refusal (no retry, no text kept);
  `max_tokens` is `LENGTH`; `end_turn` carries the text blocks; anything else is `malformed_response`.
  `stop_details.category` is not recorded, because failure diagnostics hold only numbers and booleans.
- The answer's `model` must equal the requested name or the canonical `id` that `verify` read from
  `GET /v1/models/{id}` (carried in `RemoteModelLimits.canonical_id`), or the result is rejected as
  `plan_invalidated`. The producer identity keeps the requested name.
- Usage: `input_tokens + cache_creation_input_tokens` is input, `cache_read_input_tokens` is cached input.
- HTTP: 429 with `retry-after` is the core's wait; 500 and 529 are transient; 400, 402, 404 and 413 are
  `provider_rejected`; 401 and 403 are `provider_unauthorized`; a 429 whose `error.details.error_code` is
  `enforced_spend_limit_reached` is the permanent `provider_spend_limit_reached` (the only new code).

## Identity

The decoding settings use `sampling=False`, so `decoding_temperature` is not in this adapter's identity, and
add `anthropic_effort` and `anthropic_api_version`. Other providers' identities are unchanged. The producer is
`anthropic` with `declared:<model id>`.

## Model check and exact count

After consent and the book checks, `verify` calls `GET /v1/models/{id}` once: `model_not_found` (404) and
`credential_rejected` (401, 403) stop the run before any text is sent, and `max_input_tokens` and `max_tokens`
only lower the settings. A dry run never calls it. `count_tokens` implements the `TokenCounter` port and sends
text, so composition builds it only when some project of the EPUB records consent to the current text version;
after one failure it stops asking and the estimate stays approximate.

## Prices

`providers.prices` lists the three models, dated 2026-11-21: `claude-opus-5-5` 4 / 20 / 0.20,
`claude-sonnet-5-5` 2 / 10 / 0.10 and `claude-haiku-5-5` 0.10 / 0.50 / 0.01 (input, output, cached input; USD per
million tokens). Haiku's 0.50 / 2.50 above 100,000-token prompts is not modelled: Ayvu's pieces are far smaller.

## Enforced contracts

`tests/providers/anthropic/`, `tests/providers/test_translator_settings.py`, `tests/providers/llm/test_decoding_identity.py`,
`tests/network/test_remote_http_get.py`, `tests/preferences/test_settings.py`,
`tests/composition/test_remote_run_settings.py`, `tests/interfaces/cli/test_cli_anthropic.py` and
`tests/interfaces/cli/test_cli_anthropic_dry_run.py`, with the fake server of `tests/support/anthropic_fakes.py`.
No real request is ever made.
