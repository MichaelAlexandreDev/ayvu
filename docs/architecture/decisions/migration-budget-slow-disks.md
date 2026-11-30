# Research: SQLite migration budget on slow disks

Status: Accepted
Decision-Date: `2026-11-29`
Owners: Project maintainer (acceptance); Research (measurement ownership)
Issue: [#265 — Measure the SQLite migration budget on slow disks](https://github.com/MichaelAlexandreDev/ayvu/issues/265)

## Acceptance record

Accepted on 2026-11-30 by the repository owner, through explicit approval in the development session
(translated quotation: "yes", answering the recommendation to accept this record). The acceptance covers the research,
its recommendations and the #432 implementation recorded below.

## Question

`SqliteMigrationRunner` gives each open of the project database and of the approved-memory database one budget
of 5 seconds (`budget_seconds`), with a 0.5-second busy timeout. The budget covers the lock, the connection, the
integrity check, and on an upgrade the verified backup and the migration. When it runs out, the open fails with
`MigrationError('deadline')` and the translation does not start. Should the budget stay, change, or come from a
performance profile (#102)?

The source baseline is `dc9646b`. The [harness](../../../spikes/migration-budget/README.md) and its
results in `spikes/migration-budget/results/` (one JSON and one calibration file per storage, for
example [`sd-card.json`](../../../spikes/migration-budget/results/sd-card.json)) are the evidence. The databases are synthetic, built through
the repository APIs; no book, cache or user file was read.

## Method and its limits

- **Databases.** Project histories of 0, 100, 500 and 2,000 jobs (2 artifacts, 2 provenance records and 8 usage
  records each; 2,000 jobs is 16.9 MB), and approved memory of 0, 1,000 and 10,000 entries (10,000 is 39.8 MB).
  Upgrade fixtures start one version back. Project v6 has no usage rows, so its upgrade fixtures are smaller than
  the current ones (10.9 MB at 2,000 jobs): an upgrade can be faster than a reopen at the same job count.
- **Scenarios.** Creation, reopening an up-to-date database (`unchanged`), and upgrading one version, five times
  each. Medians and worst cases are wall time of `migrate`, split by step.
- **Storage.** The owner's disk (NVMe, btrfs, page cache warm), and the stage-2 Arch image on overlayfs with each
  database evicted from the page cache before it is opened. Throttled profiles use Docker's block-layer caps:

  | Profile | Read MiB/s, IOPS | Write MiB/s, IOPS | Calibrated synchronous 4 KiB write |
  | --- | --- | --- | --- |
  | `hdd` | 100, 1000 | 100, 300 | 24 ms |
  | `hdd-fragmented` | 100, 150 | 100, 300 | 24 ms; cold random read 5 ms |
  | `usb2` | 30, 1000 | 10, 150 | 49 ms |
  | `sd-card` | 20, 1500 | 10, 100 | 73 ms |
  | `cpu-starved` | none (`--cpus 0.5`) | none | 1.5 ms |

  The cgroup counts every block request, and SQLite reads a scan one page at a time with no drive cache to absorb
  it. A cap equal to a disk's random-read IOPS therefore turns every scan into seeks. `hdd-fragmented` keeps that
  case on purpose, as the lower bound of a heavily fragmented database on a spinning disk. These are emulated
  points, not measurements of real devices; the calibration files record what each cap produced.
- **Artifacts.** Throttled times are quantized to the throttle's 100 ms slices (many results are 0.20, 0.30, 0.60
  s). One `sd-card` sample took 11.5 s in the backup copy of an empty database, most likely because its `fsync`
  waited for the 150 MB of fixtures the container had just written. It is kept as observed. It shows two real
  effects: the budget is cooperative (a stalled `fsync` overruns it), and another large write on the same slow
  disk slows an open down.
- **Not measured.** Real hard disks, SD cards or USB drives; other filesystems (ext4, NTFS, exFAT); Windows,
  macOS and mobile; network filesystems; concurrent Ayvu processes.

## Results

Median / worst of five, in seconds. A deadline is reported with its count.

| Storage | Project 500, reopen | Project 2,000, reopen | Project 2,000, upgrade | Memory 1,000, reopen | Memory 10,000, reopen | Memory 10,000, upgrade |
| --- | --- | --- | --- | --- | --- | --- |
| `native-btrfs` (warm) | 0.01 / 0.01 | 0.12 / 0.15 | 0.58 / 0.59 | 0.02 / 0.02 | 0.12 / 0.13 | 1.14 / 1.24 |
| `overlayfs` | 0.07 / 0.07 | 0.26 / 0.27 | 0.39 / 0.40 | 0.03 / 0.04 | 0.39 / 0.40 | 0.90 / 0.92 |
| `cpu-starved` | 0.05 / 0.05 | 0.25 / 0.26 | 0.50 / 0.56 | 0.03 / 0.04 | 0.41 / 0.43 | 1.32 / 1.37 |
| `hdd` | 0.29 / 0.29 | 1.08 / 1.09 | 1.10 / 1.11 | 0.12 / 0.19 | 1.49 / 1.52 | 2.68 / 2.71 |
| `usb2` | 0.29 / 0.29 | 1.07 / 1.09 | 1.59 / 1.61 | 0.12 / 0.19 | 1.50 / 1.51 | 3.94 / 3.96 |
| `sd-card` | 0.30 / 0.32 | 1.31 / 1.48 | 2.21 / 2.22 | 0.12 / 0.19 | 1.59 / 1.70 | 5.62 / 5.64 |
| `hdd-fragmented` | 1.79 / 1.80 | 5/5 deadline | 4.29 / 4.41 | 0.91 / 1.00 | 5/5 deadline | 5/5 deadline |

Creating a database takes 0.01 to 0.04 s unthrottled and 0.1 to 0.3 s throttled. Reopening an empty database takes about
2 ms everywhere. Full per-step data, including the smaller sizes, is in the JSON files.

### The dominant step

- **Reopening: the integrity check.** `PRAGMA integrity_check(1)` scans the whole database and takes 83 to 100%
  of every reopen from 500 jobs or 1,000 entries (94% or more outside the warm native run). It grows with the database, not with the
  work the caller is about to do.
- **Upgrading: the integrity check, then the backup copy.** On fast or seek-bound storage the scan dominates; on
  bandwidth-limited flash (`usb2`, `sd-card`) the backup copy does (1.8 and 2.7 s for 10,000 entries). Backup
  verification, the migration itself and the explicit fsyncs are small, except on `sd-card`, where each fsync
  costs about 0.1 s.
- **Starved CPU barely matters.** Half a CPU adds at most 0.4 s, to the largest memory upgrade.

### The cost repeats on every translation

Opening a project for a translation calls `migrate` three times (job, artifact and provenance repositories), and
each call runs the full scan. The first call reads the disk; the next two mostly hit the page cache. Approved
memory, when enabled, is opened separately. On `hdd` a project with 2,000 jobs therefore spends about 1.1 s cold
plus two warm scans (0.1 to 0.3 s each) before translating anything. Nothing in that time depends on the book.

### Capacity, a related limit

Both databases are refused above 64 MiB (`MAX_DATABASE_BYTES`, `resource_limit`), and approved-memory writes are
refused before they would exceed it. With these fixtures, that is about 7,500 jobs per project and about 16,000
approved entries (about 4 KB each). The memory limit is the closer one for a heavy user. It is the #135 design,
not a defect, but it caps the database before the budget does on every profile except `hdd-fragmented`.

## Recommendation

1. **Slowest storage that fits the budget.** On every emulated profile except `hdd-fragmented`, all opens and
   upgrades up to 2,000 jobs and 10,000 memory entries fit in 5 s, with the 10,000-entry memory upgrade on
   `sd-card` at the edge (5.6 s, finished because the budget is checked cooperatively). A seek-bound spinning disk
   exceeds the budget at 2,000 jobs and at 10,000 entries. The slowest supported storage is therefore a
   bandwidth-limited flash device or a non-fragmented hard disk, at the sizes measured.
2. **Keep the 5 s budget for now.** Raising it would hide the cost instead of removing it: on a seek-bound disk a
   translation would wait 6 s or more before starting, three times per open, and would still fail at a larger
   size. Lowering it would break `sd-card` upgrades.
3. **Do not take the budget from a performance profile (#102).** Performance profiles describe the translator
   and its throughput. Storage speed is a property of the processing folder, and the same machine can hold a fast
   and a slow folder. A profile that picks `low` for a slow translator says nothing about the disk.
4. **Remove the repeated full scan (follow-up issue).** The scan is the dominant step and it repeats three times
   per translation, so it is the lever. Options, in order of preference, all needing a decision because they
   change what an open promises:
   - scan once per database per process, and only connect for the remaining opens in the same command;
   - run the full scan only before an upgrade and its backup, where a corrupt database must not be copied, and on
     an explicit check command; reopen with the cheap identity, version and ledger checks that `connect` already
     makes;
   - keep a full scan on every open but give it its own budget that grows with the database size.
5. **Give upgrades room (same follow-up).** An upgrade happens once per release and copies the whole database. If
   the scan budget changes, an upgrade budget proportional to the database size (within the runner's existing
   30 s cap) keeps `sd-card` upgrades from failing as databases grow.

These were the research recommendations.
The scoped follow-up authorized by the maintainer is recorded below.

## What the user sees on `deadline`

The CLI prints the message used for an unreadable project folder:

> Não foi possível abrir o estado do projeto local.
> Verifique as permissões da pasta de processamento e repita. Nada foi traduzido nem escrito.

with the bare detail `deadline`, exit code `project_unavailable`. "Nada foi traduzido nem escrito" is correct
and reassuring. "Verifique as permissões" is wrong for a slow disk and for another Ayvu process holding the
lock (`busy`), and repeating may fail again the same way. The proposed change, a separate message for `deadline`
(the disk took too long; repeat; if it keeps happening, the processing folder may be on slow storage) and for
`busy`, goes to a separate issue, as the acceptance criteria require.

## Follow-ups proposed to the maintainer

- Remove the repeated full integrity scan on reopen, and size the upgrade budget (recommendation 4 and 5).
- Distinct CLI messages for `deadline` and `busy`.
- Repeat the matrix on a real hard disk and a real SD card or USB drive before claiming support for them; the
  harness runs natively with `--temp-parent` on the device to test.



## Follow-up implementation (#432)

The maintainer selected option B: current-version `migrate` opens validate the
identity, application ID, version, ledger and checksums without a full integrity
scan. Upgrades retain the full scan before opening a writer or creating/copying a
backup, and repeat validation under the write lock. Routine opening no longer
proves the entire file sound; SQLite detects damaged pages when they are read.
Stores retain typed failures and rollback; a pre-job translation storage failure
ends `project_unavailable` without translation or output writes.

Routine opens/creation retain 5 seconds and contention retains 0.5 seconds. An
upgrade gets `min(30, budget_seconds + database_bytes / 4194304)` seconds from the
original invocation start. With the default base, 4, 16, 40 and 64 MiB get 6, 9,
15 and 21 seconds respectively; the cap is 30. The conservative 4 MiB/s allowance
uses the dominant flash backup in `sd-card.json`: 31,014,912 bytes before the
10,000-entry memory upgrade, copied in a median 2.708 s (about 10.9 MiB/s).
Its new budget would be 12.395 s, against the observed 5.617 s total. The allowance
leaves room for scans, verification and fsyncs. This is an engineering margin,
not a new device benchmark.
Approved memory uses the same runner unchanged and gains both effects; the
operational cache's separate checks are unchanged.

The Docker rerun on the #432 branch (same six profiles, sizes and five cold-cache
repetitions as #265; results in
[`results/after-432/`](../../../spikes/migration-budget/results/after-432/hdd.json))
measured the change:

| Median seconds | #265 | #432 |
| --- | --- | --- |
| HDD, reopen with 2,000 project jobs | 1.076 | 0.002 |
| Fragmented HDD, reopen with 2,000 project jobs | 5.905 | 0.002 |
| Fragmented HDD, reopen with 10,000 memory entries | 5.205 | 0.002 |
| SD card, reopen with 10,000 memory entries | 1.594 | 0.002 |
| SD card, upgrade with 10,000 memory entries | 5.617 | 5.209 |
| Fragmented HDD, upgrade with 10,000 memory entries | failed 5 of 5 | 8.392 |

Every routine reopen in every profile now takes at most 4 ms (median). Upgrades
cost about what they did, since they keep the scan. The one exception is the
fragmented-HDD 10,000-entry upgrade: under #265 it hit the 5-second deadline
during the scan in all five runs; with its 31,006,720-byte database it now gets
12.39 seconds and upgraded in all five, the scan alone taking 7.35 seconds.
Deterministic tests also cover the budget table (including the 30-second cap),
absence/order of scans and typed corruption paths.
