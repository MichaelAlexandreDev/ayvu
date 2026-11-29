# Research: Native performance hotspots

Status: Proposed
Decision-Date: `2026-11-29`
Owners: Project maintainer (acceptance); Research (measurement ownership)
Issue: [#104 — Investigate Native Performance Hotspots](https://github.com/MichaelAlexandreDev/ayvu/issues/104)

## Question and decision criteria

Does internal processing on the current durable EPUB translation path justify
introducing Go, C++ or Rust? A native implementation requires a reproducible,
material internal CPU bottleneck and a plausible end-to-end benefit after
translator latency. A large cumulative orchestration time alone does not meet
that criterion. No language is selected and no optimization is implemented.

The source baseline is `4e23ff7337f3592ee9e8b07855e650ef681748be`.
The [harness](../../../spikes/native-hotspots/README.md) and
[raw evidence](../../../spikes/native-hotspots/results/linux-x86_64.json)
are the primary empirical sources. Claims apply to this synthetic workload,
interpreter and sandbox qualification, not to every EPUB or provider.

## Method and evidence qualification

Generated ZIP archives have 10, 100 or 500 short chapters with paragraphs,
inline markup, links, notes, tables and excluded elements. They use temporary
`.input` and `.output` names. No personal book, real cache or actual translator
is read. Environment defaults and the working directory are isolated, sockets
and DNS are denied, and the original synthetic input remains separate from its
translated output.

The harness invokes the [installed CLI composition](../../../src/ayvu/composition/cli.py)
with a deterministic prepared translator. Real extraction, strict checks,
chunking, SQLite cache, jobs, provenance, artifacts, scheduling, reconstruction
and validation remain active. Argument parsing, terminal rendering, discovery
and initial project creation are outside the timed boundary. Cold and warm
invocations share a project and exact cache; warm invocations must send no
requests. They do not exercise interrupted-job continuation or artifact replay.

Unprofiled repetitions measure total wall time, union of fake call intervals,
and residual Ayvu wall time. For one worker this isolates the fake. With two
workers the residual excludes internal work overlapping fake calls and is not
CPU time. The sum of fake service intervals is also retained. The 50 ms fake
delay is an illustrative sensitivity analysis, not measured model latency.

Separate zero-latency diagnostics collect the coordinator and every document
worker. Their self times are thread-seconds; cumulative functions overlap and
must not be summed. CPython 3.12's concurrent cProfile monitoring conflict
requires the stdlib `profile` fallback. Its wall-time overhead is excluded from
timing samples, but it can distort relative costs of very small Python calls.
SQLite C calls/common infrastructure remain a separate shared area instead of
being arbitrarily allocated to cache and durable repositories.

Production SQLite refuses this sandbox's UID-65534 `/` and `/tmp` ancestors
with `unsafe_path`. The recorded run explicitly permits only `/` at mode 0555
and `/tmp` at mode 1777 with that UID, in the spike's ancestor check. All other
ownership, mode, symlink and regular-file checks remain. The default harness
retains production checks. **Native revalidation is required**; these qualified
measurements are not deployment benchmarks. Load averages are attached to
every sample, including runs overlapping other host work.

The extra memory configuration uses one worker and an empty approved store.
It measures retrieval misses, not populated candidate scoring. Memory with
multiple workers is refused by the product. No conclusion about the cost of a
populated fuzzy search follows from an empty store.

## Results

The primary matrix has 108 unprofiled samples (three repetitions), plus five
additional warm-memory samples after a 45% initial min/max spread. The recheck
uses a fresh project per sample and seeds its identical exact cache with the
zero-latency fake; the measured warm invocation is configured at 50 ms and sends
no requests. The final warm-memory median uses eight samples. All raw samples
and the recheck protocol remain in the JSON.

The following are marginal medians in seconds at 50 ms/request; marginal
component medians need not add to the median total. P1/P2 mean one/two workers;
M1 means one worker with the empty approved store.

| Chapters | Mode | Cold total | Fake wall | Ayvu residual | Warm total |
| ---: | --- | ---: | ---: | ---: | ---: |
| 10 | P1 | 2.878 | 2.506 | 0.372 | 0.217 |
| 10 | P2 | 1.655 | 1.291 | 0.367 | 0.282 |
| 10 | M1 | 2.945 | 2.505 | 0.440 | 0.233 |
| 100 | P1 | 28.657 | 25.083 | 3.573 | 2.159 |
| 100 | P2 | 16.179 | 12.920 | 3.255 | 2.712 |
| 100 | M1 | 29.103 | 25.062 | 4.040 | 2.298 |
| 500 | P1 | 143.275 | 125.406 | 18.061 | 11.370 |
| 500 | P2 | 81.835 | 64.758 | 17.085 | 17.481 |
| 500 | M1 | 147.490 | 125.259 | 22.277 | 11.801 |

For P1, zero-latency cold/warm medians are 0.267/0.218 s (10 chapters),
2.733/2.184 s (100) and 13.279/10.504 s (500). At 50 ms the 500-chapter
P2 fake service sum is 125.431 s but its wall union is 64.758 s; subtracting
the sum would incorrectly produce a negative Ayvu residual. P2 improves the
cold wall median from 143.275 to 81.835 s, but worsens the warm median from
11.370 to 17.481 s. More workers are not a general internal-throughput gain.

In the actual sample at the P1 500-chapter median total, the paired breakdown
is **143.275 s = 125.213 s fake + 18.061 s Ayvu**, so Ayvu is **12.61%**.
Even eliminating all that residual gives a theoretical ceiling of 1.144x.
This is a sensitivity bound, not a predicted speedup from a language change.

### Profile interpretation and recommendation

**Recommendation: do not introduce native code on this evidence; investigate**
**repeated SQLite connection/validation work in Python first.**

P1 500-chapter diagnostic own time is shown below. These are profiled
thread-seconds, not the unprofiled 13.279/10.504 s zero-latency wall medians.
Virtual profiler roots and the disabling setprofile call are excluded;
statistics are finalized inside each task. Initial diagnostics containing
impossible idle-time accounting were discarded and all 18 were repeated.
Every final diagnostic satisfies own thread time <= (workers + 1) * wall time.

| Area | Cold own s | Cold own share | Warm own s |
| --- | ---: | ---: | ---: |
| approved_memory_similarity | 0.0074 | 0.02% | 0.0099 |
| cache_sqlite | 2.8478 | 8.00% | 3.1008 |
| chunking | 0.0145 | 0.04% | 0.0000 |
| durable_sqlite | 0.8206 | 2.30% | 0.8915 |
| epub_zip | 0.3053 | 0.86% | 0.3297 |
| html | 5.2139 | 14.64% | 5.7422 |
| other | 18.8530 | 52.93% | 18.1191 |
| scheduling | 0.0137 | 0.04% | 0.0103 |
| sqlite_shared | 7.0486 | 19.79% | 9.0212 |
| strict_result | 0.4874 | 1.37% | 0.2281 |
| translator_fake | 0.0073 | 0.02% | 0.0000 |

The largest own-time functions are SQLite execute (126,325 calls; 5.328 s),
OS stat (480,818; 1.868 s), type checks (3,182,833; 0.853 s), close
(17,574; 0.695 s) and SQLite connect (9,524; 0.599 s). General path,
dataclass, serialization, hashing and OS/library costs remain in other.
Scheduling includes bare lock operations; its parallel thread-seconds also
include waits and profiler-induced waiting, not just useful CPU work.
No isolated Python parsing/chunking/scoring algorithm dominates this profile.

As an **optimistic projection**, halving the shared SQLite area's 19.79%
own-time share would correspond to approximately 1.787 s, or
1.25% of the 50 ms P1 cold total, if the profile distribution
transferred to unprofiled execution. This is not a measured optimization gain.
A follow-up should count connections/queries and test document-scoped reuse
without weakening identity/schema/ledger checks, leases or crash recovery.
Do not hold a writer lock during provider calls. Warm runs, where all time is
internal, are a better target for evaluating such an optimization.

The 50 ms residual differs from the zero-latency residual; do not extrapolate
a constant overhead from the zero-latency run. Host load, wakeups and I/O timing
can affect it. Concurrency benefits depend on a real backend: the independent
sleeping fake does not establish actual model throughput. Populated similarity
and native-host timings remain evidence gaps, not reasons to start a rewrite.

## Source interpretation and alternatives

The [SQLite connection boundary](../../../src/ayvu/kernel/sqlite/migrations.py)
rechecks file identity, schema version, application ID and migration ledger for
short transactions. These checks preserve invariants. Reducing their repetition
requires a separately reviewed lifetime/transaction design, not removing safety
checks from a hot loop. The harness's sandbox allowance is not a proposed
production optimization.

Go, C++ and Rust would all introduce another runtime or FFI boundary, packaging
and maintenance work. None eliminates SQLite transactions or filesystem calls
by itself. Candidate similarity already delegates its ratio calculation to
[RapidFuzz](../../../src/ayvu/knowledge/memory/fuzzy.py), while normalization and
retrieval policy stay in Python. Populated-search evidence is still missing.

No persisted identity, provider contract, network policy, migration, installed
dependency or product command changes. Removing this research harness rolls
back the experiment without affecting user state. Follow-up proposals remain
drafts for the maintainer; this record remains Proposed until explicit acceptance.
