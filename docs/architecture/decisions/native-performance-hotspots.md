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
interpreter and host, not to every EPUB or provider.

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

Measured natively on 2026-11-29 (Linux x86_64, 12 logical CPUs, CPython 3.12.12), with
temporary folders on tmpfs, while an unrelated interactive application used about two cores
(load average 2.8 to 5.0, recorded with every sample). The 50 ms cold totals that carry the
conclusion vary by at most 3.2% between repetitions; short warm and zero-latency runs vary by up
to 18%, so only medians are compared. An earlier run inside the agent sandbox, which needed a relaxed ancestor check,
is superseded and not used; the harness has no such relaxation.

The extra memory configuration uses one worker and an empty approved store.
It measures retrieval misses, not populated candidate scoring. Memory with
multiple workers is refused by the product. No conclusion about the cost of a
populated fuzzy search follows from an empty store.

## Results

The primary matrix has 108 unprofiled samples (three repetitions). All raw samples remain in the JSON.

The following are marginal medians in seconds at 50 ms/request; marginal
component medians need not add to the median total. P1/P2 mean one/two workers;
M1 means one worker with the empty approved store.

| Chapters | Mode | Cold total | Fake wall | Ayvu residual | Warm total |
| ---: | --- | ---: | ---: | ---: | ---: |
| 10 | P1 | 2.939 | 2.504 | 0.435 | 0.335 |
| 10 | P2 | 1.712 | 1.293 | 0.418 | 0.417 |
| 10 | M1 | 3.010 | 2.504 | 0.506 | 0.332 |
| 100 | P1 | 28.937 | 25.040 | 3.897 | 2.849 |
| 100 | P2 | 16.804 | 12.972 | 3.827 | 4.012 |
| 100 | M1 | 29.730 | 25.040 | 4.691 | 2.931 |
| 500 | P1 | 145.408 | 125.201 | 20.201 | 14.679 |
| 500 | P2 | 84.732 | 64.910 | 19.853 | 20.320 |
| 500 | M1 | 149.213 | 125.201 | 24.012 | 14.656 |

For P1, zero-latency cold/warm medians are 0.396/0.318 s (10 chapters),
3.650/2.900 s (100) and 17.517/13.771 s (500). At 50 ms the 500-chapter
P2 fake service sum is 125.463 s but its wall union is 64.910 s; subtracting
the sum would incorrectly produce a negative Ayvu residual. P2 improves the
cold wall median from 145.408 to 84.732 s, but worsens the warm median from
14.679 to 20.320 s. More workers are not a general internal-throughput gain.

In the actual sample at the P1 500-chapter median total, the paired breakdown
is **145.408 s = 125.206 s fake + 20.201 s Ayvu**, so Ayvu is **13.89%**.
Even eliminating all that residual gives a theoretical ceiling of 1.161x.
This is a sensitivity bound, not a predicted speedup from a language change.

### Profile interpretation and recommendation

**Recommendation: do not introduce native code on this evidence; investigate**
**repeated SQLite connection/validation work in Python first.**

P1 500-chapter diagnostic own time is shown below. These are profiled
thread-seconds, not the unprofiled 13.279/10.504 s zero-latency wall medians.
Virtual profiler roots and the disabling setprofile call are excluded;
statistics are finalized inside each task. Every one of the 18 diagnostics
satisfies own thread time <= (workers + 1) * wall time.

| Area | Cold own s | Cold own share | Warm own s |
| --- | ---: | ---: | ---: |
| approved_memory_similarity | 0.0113 | 0.03% | 0.0121 |
| cache_sqlite | 3.4562 | 8.10% | 2.9602 |
| chunking | 0.0185 | 0.04% | 0.0000 |
| durable_sqlite | 1.0361 | 2.43% | 0.9089 |
| epub_zip | 0.3404 | 0.80% | 0.3616 |
| html | 5.9499 | 13.94% | 5.9871 |
| other | 22.6040 | 52.97% | 17.6542 |
| scheduling | 0.0174 | 0.04% | 0.0100 |
| sqlite_shared | 8.6427 | 20.25% | 6.6338 |
| strict_result | 0.6013 | 1.41% | 0.2239 |
| translator_fake | 0.0103 | 0.02% | 0.0000 |

The largest own-time functions are SQLite execute (126,325 calls; 6.490 s),
OS stat (480,818; 2.220 s), type checks (3,182,833; 0.997 s), close
(17,574; 0.799 s) and SQLite connect (9,524; 0.780 s). General path,
dataclass, serialization, hashing and OS/library costs remain in other.
Scheduling includes bare lock operations; its parallel thread-seconds also
include waits and profiler-induced waiting, not just useful CPU work.
No isolated Python parsing/chunking/scoring algorithm dominates this profile.

As an **optimistic projection**, halving the shared SQLite area's 20.25%
own-time share would correspond to approximately 2.045 s, or
1.41% of the 50 ms P1 cold total, if the profile distribution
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
checks from a hot loop.

Go, C++ and Rust would all introduce another runtime or FFI boundary, packaging
and maintenance work. None eliminates SQLite transactions or filesystem calls
by itself. Candidate similarity already delegates its ratio calculation to
[RapidFuzz](../../../src/ayvu/knowledge/memory/fuzzy.py), while normalization and
retrieval policy stay in Python. Populated-search evidence is still missing.

No persisted identity, provider contract, network policy, migration, installed
dependency or product command changes. Removing this research harness rolls
back the experiment without affecting user state. Follow-up proposals remain
drafts for the maintainer; this record remains Proposed until explicit acceptance.
