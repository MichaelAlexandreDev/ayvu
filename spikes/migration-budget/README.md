# SQLite migration budget research (#265)

This harness measures the production `SqliteMigrationRunner` with synthetic project
history and approved translation memory. It changes no product settings or code.
Real disk measurements and the architecture recommendation are a later maintainer task.
No measurement results are supplied here.

## Scenarios and fixtures

- Creation from a missing database, once per database family per repetition.
- Opening an already current database (`unchanged`) at each requested population.
- Upgrading the immediately previous released version, including the runner's
  verified, retained backup, at each requested population.

Defaults include empty projects, project histories at 100, 500 and 2,000 jobs,
and approved memory at 0, 1,000 and 10,000 entries. Each synthetic job has two
published payloads, extraction/publication provenance and eight usage records.
Each memory entry is created and human-approved through repository commands,
with two real provenance records in a separate synthetic project database.
No provider runs; all text is generated. Payloads are small synthetic byte strings,
not EPUBs. These histories approximate storage volume, not a production corpus.

Fixtures use public repository methods, never ad hoc SQL. The runner bootstraps
the previous version with `target_version`; a runner with that released registry
prefix allows repository operations against the old schema. Project v6 lacks the
`operation` column that the current usage writer requires, so v6 fixtures omit
usage rows and explicitly report `usage_omitted: true`. Current project fixtures
include usage. Memory v2 supports the current write API and is fully populated
before upgrading to v3. This asymmetry matters when comparing sizes and timings.

A `TemporaryDirectory` owns every database, backup, payload and synthetic manifest.
Callers can select its parent but cannot supply fixture paths. All internal names
are fixed or generated beneath that root. Cleanup removes that owned tree even
on failure. Only the requested JSON is written outside it. There is no default
workspace, cache, book or network access.

## Native invocation

Use the repository's Python environment (Ayvu's normal dependencies are required;
the harness adds only standard-library imports):

```bash
uv run python spikes/migration-budget/measure.py \
  --output-dir /tmp/migration-native --label native --repetitions 5
PATH="$PWD/.venv/bin:$PATH" python3 spikes/migration-budget/measure.py \
  --quick --output-dir /tmp/migration-smoke
```

Options include `--project-sizes 100,500,2000`, `--memory-sizes 1000,10000`,
`--temp-parent /path/on/tested/filesystem`, `--read-bps`, `--write-bps` and `--cpus`.
Zero is always included in size lists. `--quick` overrides sizes with small nonempty
fixtures and uses one repetition; it is a functional smoke test, not budget evidence.
Throttle options only record labels: the caller applies the actual constraints.
Each output directory receives `measurement.json`; choose separate directories to
retain separate runs. Migration failures are recorded and return a nonzero exit.
Fixture failures produce `setup_error` instead of fabricated samples. The normal
5-second budget and 0.5-second busy timeout remain in force, including during setup.
An `unsafe_path` on sandbox ancestors is a refusal, not a slow-disk measurement.

## Stage-2 Docker invocation

The [runner](run-docker.sh) builds the exact Arch stage-2 image using
[the existing Dockerfile](../../docker/Dockerfile) and the pinned Arch base selected
by [docker-tests.sh](../../scripts/docker-tests.sh). Image building needs its normal
network access; every measurement container uses `--network none`.

```bash
bash spikes/migration-budget/run-docker.sh /dev/DEVICE_BACKING_DOCKER --repetitions 5
```

The maintainer must identify the existing host block device backing Docker's data
root. No device is created, formatted, mounted or accessed directly; Docker receives
only its cgroup bandwidth limits. No loop devices, sudo or privileged containers are
used. These explicit task instructions supersede the issue's loop-device example.
The source and harness arrive via a tar stream; synthetic storage stays on the
container's writable overlayfs, and JSON is copied out after the container stops.
Runs are sequential and containers are removed, including on failure. Results go
to `results/overlayfs.json`, `hdd.json`, `sd-card.json`, `usb2.json` and
`cpu-starved.json`. The script stops on failure so that it cannot silently claim
complete coverage. Inspect the saved JSON, resolve the cause, then rerun.

Experimental caps (equal reads and writes) are 50 MiB/s for the HDD label,
5 MiB/s for SD and 20 MiB/s for USB 2. These are deliberately separated bandwidth
points chosen to explore the budget; they are not measured hardware performance
or claims about all devices in those classes. The CPU case uses `--cpus 0.5`
without an I/O cap. The baseline has no cap. Page-cache hits, filesystem metadata,
seek latency and fsync latency are not simulated by bandwidth caps. Docker's
storage driver, cgroup setup and host device mapping determine whether throttling
actually takes effect. Verify effective I/O and host load before treating results
as evidence; labels alone do not prove enforcement. Repeat on real target storage
for latency-sensitive conclusions. Keep host-load observations alongside results.

## Timing and JSON schema (version 1)

`machine` contains CPU model, logical cores, architecture, kernel release, OS,
Python version, filesystem type selected by longest matching `/proc/mounts` entry,
and filesystem device major/minor. It excludes hostname, mount source, mount paths
and mount options. `settings` records populations, repetitions, supplied throttle
labels, unchanged runner defaults and the uncontrolled page-cache condition.
Strings are scrubbed of HOME and account names, including caller-supplied labels.
No raw exceptions, SQL, text, absolute paths or user names are serialized.

Each `results` row identifies database family, population, scenario and target
version. Successful setup includes actual population counts. Each repetition has
total wall time, status/error code, before/after database bytes, source/target
versions, verified-backup flag, step durations and call counts. Failed samples
retain partial timing; summary medians/worst cases include them, and `status_counts`
must be inspected before interpreting any budget conclusion. They are observed
failure durations, not estimates of how long successful completion would take.

Step keys are `lock`, `connect`, `integrity`, `backup_copy`, `backup_verify`,
`apply`, `fsync_file`, `fsync_directory` and `other`. Scoped wrappers instrument
only this script's runner instances and temporarily wrap the module lock context.
Lock time includes acquisition and release, excluding its protected body.
`integrity` wraps `PRAGMA integrity_check(1)`, which scans the database and stops
reporting after the first problem. Backup verification runs twice for upgrades;
creation also uses the verification method for its staged database. `apply`
includes SQL and SQLite commit work; SQLite's internal fsyncs remain within the
commit/copy timing. Explicit runner fsyncs have their own file/directory keys.

`steps_seconds` are exclusive, with nested durations subtracted. Uninstrumented
work, including schema/ledger checks and connection closing, appears in `other`.
`inclusive_steps_seconds` expose nested cost without pretending those values are
additive. Each step and the total have median/worst summaries. `dominant_step`
uses the highest median exclusive duration; samples also name their own dominant
step. Absent operations have zero time/calls, not missing keys. Fixture generation,
fixture copies and JSON writing are outside measured migration time. Copies and
population warm the page cache: these runs do not establish cold-read latency.

`project_open` instruments `migrate` while constructing the real
`open_translate_project` composition twice, using a synthetic manifest and a runtime
that refuses execution. This research-only probe imports the composition builder;
production entry points and registrations remain unchanged. It counts storage
construction, not a full CLI translation: preflight, provider-specific consent,
usage setup and optional memory may add opens. Missing composition dependencies
or refused storage are reported as `unavailable`, with no inferred call count.

## Verification

[Research tests](../../tests/research/migration_budget/test_measure.py) exercise
confinement, JSON privacy and quick CLI scenarios/steps, including verified upgrade
backups and no backup on unchanged opens. They isolate HOME and use no network.
On a host whose ancestor ownership fails the production path policy they skip
explicitly, rather than relaxing the guard. The repository architecture link check
also covers this README. All harness files/functions follow D10 even though spikes
are outside the current size-ratchet scan scopes.
