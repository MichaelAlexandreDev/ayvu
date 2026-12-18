# Remote providers and consented egress

The contract a remote model provider follows, from
[#379](https://github.com/MichaelAlexandreDev/ayvu/issues/379). It sits on the [LLM core](providers.md#llm-core)
like [Ollama](providers-ollama.md), under the `remote` policy of the
[HTTP policy contract](../cross-cutting/network-policy.md#remote-egress-379). Its threat assessment is the
[remote egress entry](../decisions/product-threat-model.md#remote-egress-379); the user-facing page is the
[network policy guide](../../guide/network-policy.md). [Anthropic](providers-anthropic.md) (AI-07) and [OpenAI](providers-openai.md) (AI-08) are the remote providers; a
provider only declares its hosts, retention claim and credential variable.

## Modules

| Module | Layer | Responsibility |
| --- | --- | --- |
| `ayvu.network.policy` | Domain | `NetworkPolicy.REMOTE`: HTTPS to declared hosts only, loopback still allowed, never a default |
| `ayvu.network.remote_http` | Provider | `RemoteHttpClient`: `trust_env=False`, verified TLS, every hop decided again, only 307/308 to a declared host, credential headers only to the authorized host, a shared rate limiter, pre-send-only POST retries, typed `RemoteTransportError` |
| `ayvu.providers.remote` | Domain | `RemoteModelAdapter` (what an adapter declares), the opaque `RemoteCredential`, `credential_from_environment` and `check_remote_adapter` |
| `ayvu.projects.consent` | Infrastructure | Project schema version 5: `remote_egress_consents` and `SqliteRemoteConsentRepository` (current, grant, revoke) |
| `ayvu.composition.builders.remote` | Composition | `REMOTE_ADAPTERS` (Anthropic, OpenAI), `egress_notice` and the preflight that keeps book text on the machine until every check passes |
| `ayvu.composition.builders.remote_consent` | Composition | The project's `ConsentGate`, its scope during model preparation, and `revoke_remote_consent` |
| `ayvu.interfaces.cli.commands.consent` | Interface | `ayvu consent revoke <epub or project id> [--translator NAME]` |

`composition.builders.rich_provider` treats a registered remote adapter as a model translator
(`IdentitySource.REMOTE_MODEL`) and prepares it inside the book's consent scope; `composition.cli` exposes
`remote_egress_notice` and `revoke_remote_consent` as named factories. The CLI's root `--consent-remote`
answers for developer mode; the guided and common modes ask through `run_support._remote_consent`.

## What an adapter declares

- `ADAPTER_ID`: the translator name and the producer's provider.
- `BASE_URL` and `ALLOWED_HOSTS`: `https://` only; `host` (port 443) or `host:port` entries. A host that
  is not declared is unreachable, even through a redirect.
- `RETENTION_CLAIM`: the provider's published terms in one line, shown in the consent question, the plan
  and the report. It is a claim Ayvu repeats, not a guarantee it enforces.
- `CREDENTIAL_ENV`: the provider's standard environment variable. No provider SDK is used, because an SDK
  brings its own HTTP client; all HTTP goes through `ayvu.network`.
- `DECLARED_CODES`, `producer(model)`, `snapshot(model, now, timeout_seconds=...)` and
  `model(client, credential, model)`, which returns the `ModelPort` the core calls. Optionally:
  `llm_settings(settings)`, `verify(client, credential, model)` (a once-per-run model check that sends no text and
  returns `RemoteModelLimits`) and `token_counter(...)`, used by composition only when present.

## Preflight order

Every refusal happens before the book is read and before any request is sent:

1. previews, cache-only runs and more than one worker are refused (also at selection); a dry run is an
   estimate made on this machine that sends nothing and never reaches this preflight ([usage](providers-usage.md));
2. the network decision must be `remote` and land on a declared host;
3. the credential is read now, from `CREDENTIAL_ENV`, validated as visible ASCII (U+0021–U+007E),
   and kept as an opaque `RemoteCredential`; invalid characters are refused with `invalid_credential`
   and a message naming the variable, before consent or HTTP, without trimming or repairing the value;
4. the project's consent to the current text version (`remote-egress-v1`) is checked or asked once;
   without a project there is no gate and the run is refused;
5. the book and the cache are checked, then the adapter's `verify` runs once if it has one; only then is the
   `LlmBinding` built, one client per worker.

## Retry safety (#449)

A POST is retried within `retry_delays` only when the transport proves that connecting failed before
the request was written: `ConnectTimeout`, or urllib3's `NewConnectionError` (including its DNS-failure
subclass `NameResolutionError`), directly or inside `MaxRetryError`. A generic `ConnectionError`,
including `ProtocolError` / `RemoteDisconnected` after sending the body, becomes `connection_unknown`.
Both remote adapters map it to `provider_unavailable` with `DeliveryState.UNKNOWN`; the core does not
retry it and the meter keeps its full worst-case reservation.

POST read timeouts and 5xx responses are also never retried. This deliberately conservative decision
avoids assuming that a server error cannot follow billable work. GET model checks retain connection
and 5xx retries; their timeouts still stop. The core retains its separate bounded 429 wait. No
idempotency key or transport-to-meter hook is introduced. See [cost accounting](providers-usage.md#the-cap-q2-q3).

Unexpected exceptions while preparing or sending a request become `RemoteTransportError("request")`.
Only a bounded code escapes; the original exception is absent even from `__context__`, since header
encoding errors can hold the whole credential. A consented dry-run token counter refuses an invalid
credential with the same configuration message; a missing credential still leaves the estimate approximate.

## Privacy and persistence

- The credential never reaches configuration, checkpoints, the cache, provenance, reports, logs, the
  consent record or output; `RemoteCredential` does not print or serialize.
- The consent row holds the project id, the provider, the UTC time and the text version, nothing else.
  A new text version is asked again; `consent revoke` deletes the rows.
- Producer identity and cache identity follow the [LLM core](providers.md#llm-core): the provider and
  its versioned model id are part of the producer, so a remote result never reuses a local one.
- Resuming a remote job is not supported yet; it is refused like any unknown original model.

## Enforced contracts

`tests/network/test_network_policy_remote.py`, `tests/network/test_remote_http.py`,
`tests/providers/test_remote.py`, `tests/projects/test_consent.py`, `tests/projects/test_project_schema.py`,
`tests/composition/test_remote_preflight.py` and `tests/interfaces/cli/test_cli_remote_consent.py`, with
the fake adapter and instrumented wire of `tests/support/remote_fakes.py`.
