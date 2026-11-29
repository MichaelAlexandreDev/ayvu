# Native performance hotspot research (#104)

This executable research harness measures the existing durable EPUB translation
path. It proposes no optimization and changes no production module.

## Run

From the repository root, with the normal development environment installed:

```sh
uv run python -B spikes/native-hotspots/profile.py --quick --output /tmp/native-quick.json
uv run python -B spikes/native-hotspots/profile.py --repetitions 3 --output /tmp/native-full.json
```

The full defaults are 10, 100 and 500 short chapters, 0 and 50 ms per request,
three repetitions, one and two workers, and an additional one-worker case with
an empty approved-memory store. Each cold run is followed by a warm run against
the same project and exact v2 cache. This is a fresh invocation after a completed
job, not recovery of an interrupted job or replay from its raw-results artifact.
The harness refuses a cold run without requests or a warm run with requests.
`--sizes 100 --latencies-ms 50 --repetitions 5` can repeat a noisy subset.

All prose is generated. ZIP bytes are built using the same pattern as
`tests/support/epub_fakes.py`, without importing tests or additional dependencies.
There are paragraphs, emphasis, links, notes, tables, and excluded code, pre,
SVG, script and style content. The paragraph exceeds the 300-character chunk
limit. Chapters use distinct strings so repetition cannot create artificial
cross-chapter hits. Archives use `.input` and `.output` temporary names; no
`.epub` or `.pdf` file on the machine is opened or created by the harness.

`HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `TMPDIR` and the working directory
are isolated before Ayvu is imported. Sockets and DNS are denied. Only the
explicit output JSON survives cleanup. It contains no book strings, project
identifiers, usernames, hostnames, or absolute paths. Output goes to the exact
requested destination; its parent must already exist.

## Product boundary

`workload.py` builds a synthetic project and invokes
`ayvu.composition.cli._translate_in_project` with `_BookRequest` and `_BookHooks`,
the same boundary used by the CLI. Only the prepared translator is a fake; the
rich provider adapter, strict checks, extraction, chunking, cache, jobs,
provenance, artifacts, scheduling, reconstruction and validation remain real.
The fake prepends `PT:` and preserves placeholders, using no HTTP transport.
CLI argument parsing, configuration discovery, language discovery, terminal
rendering and initial project creation are outside the timed boundary.

`TranslatorMeter` records all fake request intervals. `translator_wall_seconds`
is their union, not their sum: subtracting a sum from wall time would double-count
overlapping parallel requests. `translator_service_seconds` retains that sum.
`ayvu_seconds = total_seconds - translator_wall_seconds` is a **residual wall
metric**, including small meter/bookkeeping overhead. With parallel workers it excludes internal work overlapping a fake
request; it is not CPU time. One-worker samples provide the clean decomposition.

## JSON schema (version 1)

The JSON uses one compact object per sample/diagnostic row. The recommendation
contains human-readable tables; `python -m json.tool` can expand the raw data.

| Field | Meaning |
| --- | --- |
| `machine`, `python` | OS, architecture, logical CPU count, interpreter version; no host identity |
| `sizes`, `latencies_ms`, `repetitions` | Requested matrix |
| `samples` | Unprofiled individual timings, request counts, scenario keys and `/proc/loadavg` before/after |
| `medians` | Median total, fake wall, fake service and Ayvu residual; total min/max per scenario |
| `diagnostics` | Separate zero-latency profiled cold/warm executions per size and worker/memory configuration |
| `profile.top_self`, `profile.top_cumulative` | Top 20 functions, sanitized file labels, lines, calls and seconds |
| `profile.areas` | Area call/function counts, summed self seconds and maximum function cumulative seconds |
| `profile.worker_profiles` | Number of document task profiles merged into the coordinator profile |
| `profile.profiler` | `cProfile`, or the Python 3.12+ stdlib `profile` fallback |
| `sandbox_ancestor_adaptation` | Whether the explicit sandbox-only ancestor allowance was enabled |

Areas are `html`, `chunking`, `strict_result`, `cache_sqlite`, `durable_sqlite`,
`approved_memory_similarity`, `scheduling`, `epub_zip`, `sqlite_shared`,
`translator_fake` and `other`. Classification is by owning file and selected
builtin names. SQLite C primitives and the common migration/connection layer
are reported under `sqlite_shared`, not silently charged to cache or provenance.
Cache and durable areas include their Python readers/writers; the durable area
also includes artifact payload I/O and job validation. `other` retains general
Python/OS/library overhead instead of assigning it speculatively.

Self times are additive **thread-seconds**, including coordinator/worker waiting;
they are not additive wall fractions for parallel runs. Maximum cumulative
function times overlap across areas and must never be added. Profiles diagnose
costs; unprofiled medians determine elapsed-time claims. Concurrent cProfile
instances conflict over a monitoring ID on the tested CPython 3.12 and 3.14.
On 3.12+ the stdlib `profile` fallback uses wall timers and ignores the unmatched initial `setprofile` return
event delivered in that version. It has substantially more overhead than
cProfile; its diagnostic seconds must not be used as production latency.
Task statistics are finalized immediately. Virtual roots and the disabling
`setprofile` call are excluded: deferred finalization would charge thread idle
time to profiler machinery. Bare lock operations are counted as scheduling;
SQLite fetch primitives remain in the shared SQLite group.

## Recorded timing example

Linux x86_64, 12 reported logical CPUs, Python 3.12.12; qualified sandbox run.
The 0/50 ms totals below are medians of three cold P1 runs. The decomposition
uses the actual sample at the median 50 ms total, so its components add exactly.

| Chapters | 0 ms total s | 50 ms total s | Paired fake s | Paired Ayvu s | Ayvu share |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 0.267 | 2.878 | 2.506 | 0.372 | 12.92% |
| 100 | 2.733 | 28.657 | 25.083 | 3.573 | 12.47% |
| 500 | 13.279 | 143.275 | 125.213 | 18.061 | 12.61% |

The noisy 500-chapter warm-memory case was repeated five more times, giving an
eight-sample median of 11.801 s. Its cache was seeded at zero fake latency in
fresh projects; the measured warm calls still use the 50 ms configuration and
send no requests. Profiles and all timings are retained in the linked JSON.

## Sandbox qualification and limits

This sandbox exposes `/` as UID 65534/mode 0555 and `/tmp` as UID 65534/mode
1777. Production SQLite ancestor ownership checks correctly refuse them with
`unsafe_path`. For **research only**, `--sandbox-ancestors` accepts those exact
two metadata combinations in the ancestor check. It does not change `src/`,
file checks, symlink checks, hardlink checks, mode checks, or database operations.
The default command retains the original checker. Recorded sandbox results
must be repeated natively before treating timings as deployment evidence.

The fake's 50 ms latency is illustrative, not measured translator performance.
It does not model token generation, queueing, rate limits, retries or contention
with an actual local model. Zero latency isolates internal processing; 50 ms
shows sensitivity to backend delay. The memory case measures empty approved
retrieval only. It does not exercise candidate similarity scoring, populated
memory search, legacy compatibility, LLM batching or a remote provider. Workers
with approved memory are refused by the product, so that combination is omitted.
Short synthetic chapters do not establish bounds for large tables, deeply nested
markup, or very large archives. Host load and concurrent Docker work affect
results; retain all repetitions, inspect ranges, repeat noisy subsets and use
medians. No disk throttling or Docker is part of this experiment.

The [recorded JSON](results/linux-x86_64.json) and
[proposed recommendation](../../docs/architecture/decisions/native-performance-hotspots.md)
retain the evidence and its qualification. These results do not select Go,
C++ or Rust and do not authorize a native implementation.
