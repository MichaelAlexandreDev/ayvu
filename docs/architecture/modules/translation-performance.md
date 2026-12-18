# Automatic performance tuning

`performance` owns pure `BenchmarkLevel` observations, `PerformanceChoice`, provider-bounded
`performance_levels` and `choose_performance`. It imports only the existing kernel presets.
`performance_benchmark` owns `measure_performance`, `BenchmarkRun` and the fixed `SYNTHETIC_TEXT`;
it accepts a probe and monotonic clock, and holds no book, cache, project or provenance port.
Both modules are exported through `ayvu.translation`. No persisted identity or schema changes.

`composition.builders.performance` authorizes loopback-only probes and builds the existing
LibreTranslate or Ollama clients, rich providers and strict result validation. `ProbeBudget`
shares the wire-request/deadline/rate limits across clients, discovery and pivot hops. No
remote provider or secret is acquired. Ollama loads the resolved model through the same client's
`chat` operation with empty messages, sharing the request counter but using a separate 120-second
loading budget. Successful loading precedes one synthetic probe whose answer has its own
180-second limit (`OLLAMA_PROBE_SECONDS`; 29 to 139 seconds were measured on a laptop, #442). A valid response
keeps `standard` regardless of latency; timeout selects `low` as slow and invalid output selects
`low` as failure. Its measured latency is shown in the plan; loading latency is excluded.
LibreTranslate retains its 20-second measurement deadline and selection rules. `PerformanceTuning.model_loaded` informs the plan, while `model_load_timeout`
is distinct from a measured probe timeout. Neither field changes persisted identity. `composition.cli.automatic_performance` is the named
CLI boundary; `interfaces.cli.automatic_performance.automatic_controls` reapplies explicit
flags, keeps the `standard` chunk limit unless one is given (it is part of the cache identity),
and presents the choice in the ordinary plan. `kernel.values.PERFORMANCE_PROFILES`
registers `auto` as an admission preset starting from `standard`; only resolved settings reach
translation and fingerprints. The existing `PERFORMANCE_PROFILE_SELECTION` catalog feature
covers this new value; Lite retains its fixed preset and no new edition entitlement is added.

The [performance guide](../../guide/performance.md) specifies budgets, payload, selection,
refusals and synchronous timeout limits. Tests mirror these modules in `tests/translation/`,
`tests/composition/test_performance.py` and `tests/interfaces/cli/test_automatic_performance.py`.
