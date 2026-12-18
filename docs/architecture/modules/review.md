# Review exchange and application

Implementation: Implemented; shared application use cases and CLI orchestration are connected.

Related issue: [#148 — Define a markup-safe versioned review exchange contract](https://github.com/DevStarrk1137/ayvu/issues/148)

## Versions and encoding

The package schema and CSV codec have independent versions:

| Version | Value | Owns |
| --- | --- | --- |
| `schema_version` | `2` | Project, source, machine-artifact, format, document, locator, unit, text and protected-part contract |
| `schema_version` | `3` | Version 2 plus the five informative columns of an LLM review (#384); see [LLM review](#llm-review-384) |
| `codec_version` | `1` | CSV preamble, metadata spelling, columns, escaping, nulls and byte encoding |

The first CSV record is `AYVU-REVIEW-PACKAGE,2,<canonical JSON metadata>`. The
second record contains the fixed ordered columns listed in
[`review/exchange_model.py`](../../../src/ayvu/review/exchange_model.py). Rows are sorted by
`(document_ref, unit_id)` on export and re-encoding. Metadata and protected-part JSON use ASCII
escaping, sorted object keys, compact separators and no non-finite numbers. CSV
uses RFC-style double-quote escaping and minimal quoting. The writer emits UTF-8
without BOM, CRLF record endings, and a final CRLF. The reader accepts LF or CRLF
record endings, preserves CR/LF inside quoted cells, and rejects bare record CR.
It also accepts what a spreadsheet does on saving: a UTF-8 byte order mark, empty
cells padding the shorter first record, blank records, and a semicolon delimiter
across the whole file. A spreadsheet that converts a cell's value, such as turning
`1.50` into a number, changes the text, so the row fails its fingerprint check.
Re-encoding normalizes accepted input to canonical bytes; row identity does not
depend on input order.

Every row has exactly these columns, in this order:

1. `document_ref`, `document_revision_id`, `locator_schema`,
   `locator_schema_version`, `locator_fingerprint`, `unit_id`, `source_digest`,
   `source_text_fingerprint`, `source_text`, `machine_translation`,
   `machine_fingerprint`, `reviewed_text`, `protected_parts`, `review_status`,
   `reviewer_note`.

The metadata header holds opaque project ID and revision, source SHA-256 and
size, complete machine-artifact identity and digest/size, format/adapter/contract
versions, and the deterministic package ID. Document references and revision
IDs are opaque `doc:v1:` and `rev:v1:` hashes. Locators are represented by their
schema/version and a digest of the adapter locator; no absolute path or locator
value is exported. Unit and source identities come from the durable content
model. Text fingerprints are SHA-256 over exact UTF-8 text, with no Unicode or
whitespace normalization.

`reviewer_note` distinguishes null from empty: raw `\\N` means null, a leading
backslash is doubled, and an empty cell means an empty note. All other text
columns preserve empty strings exactly. A blank `reviewed_text` can be parsed
for inspection but cannot produce a reconstruction plan. The review status is
one of `pending`, `reviewed`, or `rejected`. Mapping needs at least one `reviewed`
row. A `pending` row keeps the machine translation, and is refused with
`pending_row_edited` if its `reviewed_text` was changed, so a correction is never
dropped silently. A `rejected` row stops the package with `review_rejected`. Only
`reviewed` rows are recorded as human work. There is no implied approval,
translation-memory insertion, or training consent.

## Spreadsheet safety and limits

The codec prefixes formula-triggering cells with the exact reversible string
`'⟪AYVU-FORMULA-ESCAPE-v1⟫`. It covers `=`, `+`, `-`, and `@` after leading
spaces, tabs, CR or LF, and conservatively escapes cells that begin with tab,
CR or LF. If user text begins with the reserved escape string, export doubles
that exact prefix. Import strips one exact prefix only. Ordinary apostrophes,
similar strings and other prefixes remain user text.

The raw-byte limit is checked before decoding. After strict UTF-8 decoding, a
bounded scanner checks CSV record width before `csv.reader` allocates a list of
cells; row, decoded-cell, total-content and metadata limits are enforced while
records are consumed:

| Budget | V2 | Legacy v1 inspection |
| --- | ---: | ---: |
| Raw file bytes | 64 MiB | 32 MiB |
| Data rows | 100,000 | 100,000 |
| Columns | 15 | 64 |
| Decoded characters per cell | 64 Ki | 64 Ki |
| Total decoded row content | 32 Mi | 16 Mi |
| Metadata characters | 16 Ki | n/a |
| Metadata cardinality/depth | 32 items / 3 levels | n/a |
| Distinct documents | 32,768 | n/a |
| Protected parts in one unit | 128 | n/a |
| Reviewer note | 8 Ki | n/a |

Path readers request at most the raw-byte limit plus one byte. UTF-8, CSV
structure, row/column counts, cell sizes, decoded content, metadata shape and
cardinality all fail with bounded code-only errors. Errors, reprs and inspection
values never include source/machine/review text, notes, raw parser detail, paths
or locator values.

## Markup-safe projection and mapping

Export creates a package ID from the immutable project/artifact/format context
and sorted document/unit/source/machine fingerprints. Each protected span is
projected to a placeholder derived from the package ID, unit ID and part index.
The `source_text` and `machine_translation` cells contain plain text plus these
placeholders; they never contain trusted markup from the importer. The
`protected_parts` JSON records each issued placeholder and the closed part kind.

Import checks the complete package against the current project, source,
machine artifact, format descriptor, documents and machine translations before
returning a plan. It rejects stale revisions, ownership or fingerprint
mismatches, duplicate/conflicting rows, missing/extra/unknown document or unit
IDs, and incompatible schema/codec/format/locator versions. The row set must
exactly cover the extracted units. Unknown documents never remain warnings on a
successful mapping.

Edited text is untrusted plain text. Only exact placeholders issued for this
package and unit can be converted to the existing structural token inputs for
`reconstruct_html`. Missing, duplicated, invented, malformed, cross-unit,
cross-package or reordered placeholders fail before a plan is returned. The
review contract conservatively requires the original placeholder order; it
does not permit moving parts even where the lower-level HTML reconstructor can
accept some nested reorderings. HTML tags, attributes, entities, URLs, paths,
spreadsheet formulas and prompt-like text have no authority. Reconstruction
restores only nodes already present in the matching `ContentDocument`.

The pure API is `export_review_package`, `encode_review_package`,
`decode_review_package` and `map_review_package` in `ayvu.review`. Construction
stays in `exchange.py`; `exchange_model.py` owns the contract and limits,
`exchange_parts.py` the placeholders, `exchange_codec.py` the in-memory codec,
and `exchange_mapping.py` the reconstruction mapping. The disk adapter
`ayvu.review.exchange_files` exposes `read_review_package` and
`write_review_package`. Mapping returns a
`ReviewReconstructionPlan` with stable `ContentDocument` and `UnitTranslation`
values for the format reconstructor. Parsing and mapping do not persist state,
publish artifacts, write provenance/events, contact providers, reconstruct or
publish an EPUB.

## Legacy and current CLI behavior

`ayvu.review.csv_import.read_review_csv` is a bounded v1 inspection reader. It
returns `LegacyReviewInspection` with redacted rows and duplicate-ID warnings;
it never creates stable identity. The review application rejects this
type with `legacy_reexport_required` before opening EPUB input or output. The
CLI `apply-review` command applies the same rule and asks for a fresh v2 package
bound to the exact durable source and machine artifact. `translate --review-output`
now delegates from its `TranslateProjectResult` to the shared review application
use case. The CLI can run side-effect-free validation with `--validate-only`, or
reconstruct and publish a new reviewed artifact. The use cases and their D106
publication protocol are documented in
[`review.md#application-use-cases`](#application-use-cases).

## Application use cases

Issue: DESKTOP-118 / #149.

## Boundary

`ayvu.review.application` defines versioned, framework-neutral command and
result values plus `ExportReviewPackage`, `ValidateReviewPackage`, and
`ApplyReviewPackage`. It imports no CLI, UI, CSV, EPUB/HTML parser, provider,
network, SQLite, or filesystem adapter. `ayvu.composition.builders.review` wires those
ports to the v2 exchange codec/mapper, read-only project readers, the EPUB
`FormatService`, job/provenance repositories, and the DESKTOP-106 artifact
publication protocol. The public adapters `review.local_files`, `review.local_context`,
`review.local_packages`, `review.local_start`, and `review.local_operations` own file
boundaries, read-only context, package resolution, operation startup, and
publication/settlement respectively. They moved from composition by the owner's
decision of 2026-11-12. They are imported directly and are not re-exported by
`review/__init__.py`, so importing review contracts loads no local I/O adapter
and cannot create an adapter import cycle (D2).

`translate --review-output` uses the exact successful `TranslateProjectResult`.
The engine retains its extracted `ContentDocument`s, structural translations,
unit IDs, and machine origin status. It no longer builds the positional v1
review projection during translation. Export refuses facade results without a
real project/job/artifact revision or complete unit lineage.

## Validation and application

Validation first inspects the bounded package bytes and computes a digest over
the complete bytes. V1 returns bounded inspection counts and
`legacy_reexport_required`; application stops before creating a job or output.
For v2, the mapper resolves the exact project revision, source fingerprint,
machine artifact revision/digest, translation job, current document revisions,
and machine unit provenance. It reconstructs the machine version into a
digest-only sink and checks that digest against the published machine artifact.
No destination, job, repository row, artifact, provenance record, provider, or
network operation is created by validation. Its evidence digest describes one
preview; it is not a capability. Apply acquires its legal job context and runs
the full package and repository validation again before reconstruction.

All mapper conflicts are fatal before reconstruction. Reconstruction is handed
to the EPUB format adapter with the validated `ContentDocument` and
`UnitTranslation` values. It writes only into the D106-owned restricted staging
artifact. The full staged EPUB is format-validated, then the source, project,
machine artifact, and machine translation job are rechecked before publication.
The original source and machine artifact destination are rejected as output
targets. Translation provenance stores only a digest of its destination so an
apply request can detect an attempt to overwrite the machine output without
storing that path.

## Publication, recovery, and lineage

D106 owns rename-before-commit files and their reconciliation journal. The
filesystem rename and SQLite/provenance/event operations are not one
transaction. A rename that has not reached the artifact commit remains an
owned reconciliation state and is never returned as a ready result. A crash
after the final lineage marker but before the job transition can be completed
idempotently when the ready artifact and marker agree. A request without that
marker is never reported as successful human review.

Lineage records link the package fingerprint, exact source revision, machine
artifact, reviewed unit IDs, and final artifact. Per-unit human records say
`human_edit_validated`, `human_kept_machine` or `human_accepted_ai_suggestion` (see
[Human decisions on suggestions](#human-decisions-on-suggestions-385)); the final operation marker says `review_applied` and is
written last. Thus a crash before the marker cannot leave a per-unit
`human_edit_applied` success claim. Export has corresponding staged rows and a
final `review_exported` marker. Human/provider/cache/TM/replay origins remain
distinct. Text, notes, document content, absolute paths, and credentials are
absent from default events and provenance projections.

Internal idempotency keys are based on the package/request fingerprints. They
are separate from CLI overwrite permission: an identical committed request
returns its original artifact, while a distinct request to an existing
destination follows the current output-conflict policy. A committed result whose
file was removed or changed can no longer be replayed, so the request runs again
as new work under that same policy, with its lineage keyed to the new job. The CLI defaults to
`<source-stem>-reviewed.epub`, returns exit code 0 for a ready result and 1 for
validation, conflict, cancellation, or application failure. `--overwrite`
allows replacing an earlier reviewed output, not the source or machine output.

## LLM review (#384)

`ayvu ai-review BOOK PACKAGE --reviewer <provider>:<model>` is role E of the
[assistance authority amendment](../decisions/ai-assistance-authority-review.md) (`PostEditCandidateGenerator`).
It reads a v2 or v3 package and writes a new v3 package; it never changes the input package, the machine
translation, its cache entries or any EPUB.

**Version 3.** The header and the 15 columns of v2, then `ai_finding` (`none`, `mistranslation`, `omission`,
`addition`, `terminology`, `fluency`, `style`, or empty when not reviewed), `ai_severity` (`minor`, `major`,
`critical`; empty for none), `ai_suggestion`, `ai_reason` and `ai_suggestion_fingerprint` (SHA-256 of the
suggestion). The package id and its placeholders are the v2 origin's: `_identity_fields` pins
`schema_version` to 2 in what the id covers, so v2 identities are unchanged (D9). A v2 package can carry no
`ai_*` value (`ai_columns_need_v3`). The codec checks the shape only: a severity exactly when the finding is
not `none`, no suggestion without a finding, a reason without a finding only as Ayvu's code `ayvu:<code>`,
a fingerprint matching the suggestion, and the row's placeholders in order. `apply-review` accepts v2 and v3
and never applies an `ai_*` column; `reviewed_text` and `review_status` keep their v2 rules.

**Selection and check** (`review/ai_review.py`). Every unit with visible text is sent, in reading order,
except rows already `reviewed`; each carries its source and machine translation in local tokens
(`__AYVU_TAG_n__`), the glossary rules whose term matches its source or
translation as the glossary matches it (tag tokens left out), and the source of its neighbours. A
suggestion gets the machine translation's outer whitespace back and passes the translation's strict check
against the source (`protected_content_is_intact`, the exact tag sequence, no XML-forbidden character) and the
package placeholder check, or it is dropped and counted while the finding stays (R01). A failed unit gets no
finding and `ai_reason = ayvu:<code>`. Only the `ai_*` columns change. An answer with an `approved` or
`review_status` key is invalid as a whole (R02).

**Prompt and reviewer** (`providers/llm/review_prompt.py`, `review_output.py`, `review.py`). The prompt has
its own revision and digest (tag `ayvu.llm_review_prompt`) and strict schema
`reviews[{id, finding, severity, suggested_text, reason}]`, all required, the optional ones nullable. Book
text travels as JSON data. `LlmReviewer` batches one document's units with the run's batch policy and calls
its model through `calls.call_model`, shared with translation (cost cap, 429 wait, cancellation); a truncated
or invalid batch is retried unit by unit, and a refusal leaves units without an answer.

**Cache** (`review/ai_review_cache.py`). Reviews live in the v2 cache under value kind `review:v1` and the
semantic operation `post_edit_review`: reviewer producer and capabilities, review prompt revision, batch and
decoding settings. The entry's source is the unit's source, machine translation, glossary rules and context,
so any change of them is another entry. The selected hints are part of this input: corrected selection changes only
the keys of units whose actual request changes (#458), without a global pipeline revision bump. Failed reviews are not cached; a repeated or resumed run pays only
for what is new.

**Job, usage and lineage** (`review/local_ai_review.py`). The package is first bound to the book by the
validation `apply-review` runs, on a copy that keeps the machine translation in every row. A review is its
own job (`ai_review_package`, one per project at a time; a killed one is settled `interrupted` by the next),
with its own `RunMeter(operation="review")`, so its `provider_usage` rows (schema 7) carry `operation =
review` and its job id, and `--max-cost` is its own cap (R05: a stop writes nothing). Each review appends one
provenance record: operation `post_edit_candidate`, actor `ai`, source `ai` (or `cache`), the reviewer as
producer, the machine unit's record as parent, the machine artifact, and the references `review_prompt`,
`machine_translation` and, with a suggestion, `suggestion`. Composition (`composition/builders/ai_review.py`)
prepares the reviewer through the translation preflight of its provider (network policy, credential, the
project's #379 consent, model check), so a refusal sends nothing (R03).

## Human decisions on suggestions (#385)

A suggestion is a candidate until a person decides (assistance authority T2). `review/acceptance.py` holds the
rules, pure on a v3 `ReviewPackage`: accept (`reviewed_text` becomes `ai_suggestion`), edit (the person's
text), or keep the machine translation (`reviewed_text` stays the machine text); each marks the row
`reviewed`. The status `rejected` keeps its meaning (it stops the package); rejecting a suggestion is a
`reviewed` row with the machine text, so the decision is recorded. Only a `pending` row can be decided
(`already_decided` otherwise). An edit is checked at once, with the strict check a suggestion passes (its
tokens exactly and in order, the source's protected parts, no forbidden characters), and a failing edit
changes nothing. `matching_units` returns the bulk set (pending rows with a suggestion, by finding and
severity) as a tuple; the person confirms its count and `accept_units` takes exactly those ids, so a
suggestion written later is not in it (R04).

`review/local_progress.py` keeps the decisions in the package file: each decision rewrites it through a
temporary file in the same folder, `fsync`, and `os.replace`; the first write keeps one `.bak` copy of the
original and never replaces it. Package id, identity columns and `ai_*` columns are unchanged, so the file
stays a valid v3 package that `apply-review` accepts, and resuming is opening the same file.

**Lineage at apply time** (`review/local_decisions.py`). Each reviewed row records one per-unit fact whose
outcome is told by the row and by the project's own records, never by the `ai_*` columns alone:
`human_kept_machine` (reviewed text equals the machine translation); `human_accepted_ai_suggestion` (the
reviewed text equals `ai_suggestion`, its fingerprint is the hash of that text, and this project's `ai-review`
recorded a `post_edit_candidate` fact for the unit with the same `suggestion` and `machine_translation`
references; that fact, which names the reviewer, is added to the new fact's parents); otherwise
`human_edit_validated`. The approval time is the application time. The per-unit facts come first and the
`review_applied` marker last. Accepted suggestions do not enter approved translation memory: no command
approves memory entries yet, so that is deferred to its own issue.

## Verification

`tests/review/test_review_exchange_codec.py` covers canonical bytes,
encoding/version/null rules, formula round-trip, bounds, and redaction.
`tests/review/test_review_exchange_mapping.py` covers identities/fingerprints,
duplicate/status failures, and placeholder attacks.
`tests/review/test_review_exchange_legacy.py` covers legacy refusal.
`tests/review/test_review_exchange_v3.py`, `test_ai_review.py`, `test_ai_review_cache.py` and
`test_local_ai_review.py` cover version 3, the review's rules, its cache and job; the command end to end is in
`tests/interfaces/cli/test_cli_ai_review.py` and `test_cli_ai_review_remote.py`. The decisions are covered in
`tests/review/test_acceptance.py` and `test_local_progress.py`, and end to end (apply, provenance, forged columns,
the `ai-review-accept` command) in `tests/interfaces/cli/test_cli_ai_review_accept.py` and
`tests/interfaces/cli/guided/test_guided_review.py`.
`tests/review/test_review_exchange_epub_integration.py` covers production EPUB
extraction, namespaced and nested markup, and side-effect instrumentation. The
tests stage structural reconstruction explicitly and do not publish an EPUB or
call a provider.

`tests/review/test_review_application_export_validate.py` covers export and
read-only validation, real transport tripwires, and cancellation.
`tests/review/test_review_application_apply.py` covers package changes after
preview, fatal conflicts, v1 refusal, idempotency versus overwrite, cancellation
safe points, redaction, and package-size limits. The real CLI review round trip
and output preservation, replay of a removed or changed result, and cancellation
against production repositories are covered in `tests/interfaces/cli/test_cli_project_review_application.py`,
`tests/interfaces/cli/test_cli_project_review_status.py`,
`tests/interfaces/cli/test_cli_project_review_races.py`,
`tests/interfaces/cli/test_cli_project_review_reconciliation.py`
and `tests/interfaces/cli/test_workflow_route_review.py`; codec and placeholder attack cases
remain in `tests/review/test_review_exchange_codec.py` and
`tests/review/test_review_exchange_mapping.py`. Legacy refusal and production
EPUB reconstruction are covered in `tests/review/test_review_exchange_legacy.py`
and `tests/review/test_review_exchange_epub_integration.py`.
