# AI review amendment: the post-edit candidate role

Status: Accepted
Decision-Date: `2026-11-10`
Owners: Ayvu repository owner and maintainer (human acceptance and product); Application + Policies (selection, authorization, classification and limits); Jobs (deadline, cancellation and outcome); Provenance (lineage); Knowledge (glossary); Profiles/Context (profile and deterministic selection); Formats (reconstruction/validation); Infrastructure (future execution and containment).
Issue: [#166 — DESKTOP-135](https://github.com/DevStarrk1137/ayvu/issues/166).

Companion of the [assistance authority decision](ai-assistance-authority.md), under the same
`Contract-ID: ayvu-assistance-authority-v1`, accepted with it on 2026-11-22 (#383, AI-09). It is the
amendment that lets the AI review of the AI providers series ([#384](https://github.com/MichaelAlexandreDev/ayvu/issues/384)
and [#385](https://github.com/MichaelAlexandreDev/ayvu/issues/385)) run under the accepted record. It adds one role
and states how that role is admitted, limited, stored and approved. It changes nothing for T, Q, S and L.

## Why an amendment

The record was written on 2026-11-10 for the desktop, before remote providers existed
([AI-05](https://github.com/MichaelAlexandreDev/ayvu/issues/379)). As written, it blocks the AI review:

1. every role has network class `none`, and even loopback is denied, so no model provider can be called;
2. N1 denies the operation until a contract accepted under the rights/purpose proposal
   ([#165](rights-purpose-governance.md), still `Proposed`) classifies it;
3. Q has no replacement text and S covers only style, while the review proposes a corrected translation;
4. storing a candidate (T1) needs a human decision and a retention contract, while the review writes its
   suggestions to the review package and a review cache;
5. the J1 ceilings (one attempt, 30 s, local CPU and RAM) were sized for an in-process local model, not for
   the LLM translation core, its batches and its waits.

## The fifth role

Vocabulary-Version `2` adds exactly one literal to the closed vocabulary. The rules of the record that are
not amended below (C1, C2, C3, C4, C5, C6, C8, P1, T0 to T3, D0, E1, F1) apply to it as written.

| Role / single responsibility | Request and allowed data | Forbidden inputs | Result category / fields | Authority and approval |
| --- | --- | --- | --- | --- |
| `PostEditCandidateGenerator` (E): review one machine translation of a unit and, when it finds a problem, propose a corrected translation | `post_edit_request_v1`; per unit, the source text, the machine translation, the glossary rules selected for it and the neighbouring visible context the LLM core already selects; `source_text`, `translation_text`, `aligned_pair`, `provenance_metadata` | C3; the whole book, raw EPUB/DOM/OPF, the cache, other projects, credentials | `post_edit_candidates_v1`; per unit, `finding` in `none`, `mistranslation`, `omission`, `addition`, `terminology`, `fluency`, `style`; `severity` in `minor`, `major`, `critical`; optional plain `suggested_text`; optional short `reason` | `candidate_only`; the machine translation, the published EPUB and the approved state never change on production; a suggestion is applied only through T2 and T3 below |

E is not a second translator. It never replaces the machine translation in the job, the cache or the EPUB,
never chooses a provider or a model, and never feeds another call. A `suggested_text` passes the strict
result check (placeholders, protected parts and markup) or it is dropped with a warning; a dropped
suggestion keeps its finding.

## Amended rules for E

- **Network (N1).** E calls a translator provider adapter, selected explicitly and independently of the
  translator, through the same network policy as translation: Ollama on `loopback`, a remote provider only
  with `--network-policy remote` and the consent of [AI-05](../cross-cutting/network-policy.md). No fallback
  to another provider, model or destination, local or remote. The denial order of N1 stays: content, then
  network.
- **Purpose (N1, #165).** The AI-05 consent for the project and the provider admits E, as it admits
  translation: sending a unit and its translation to the consented provider is the same class of operation.
  #165 still governs corpus, training, dataset and export uses; E's output is never a corpus.
- **Storage (T1).** Choosing an AI reviewer for a run is the human decision to store its candidates. They
  are stored only in the project's review package and in a review cache keyed by their own semantic
  identity (reviewer provider, model, prompt revision, source and machine translation). Their retention is
  the project's: removing the project or its cache removes them. They never become approved memory, a
  glossary term or translation cache on their own.
- **Limits (J1).** E uses the limits of the LLM translation core ([AI-01](llm-prompt-batching.md)): its batch
  budget, `max_tokens`, timeouts, the wait on a provider's 429 and the split of a truncated batch. Its tokens
  are counted and capped ([AI-06](../modules/providers-usage.md)) separately from translation tokens. The
  fixed CPU, RAM and 30 s ceilings stay with T, Q, S and L.
- **Failure.** A refusal, an invalid answer or a failed call ends that unit's review with a finding-free
  result and a recorded reason; it never fails, changes or resumes the translation job.

## Human approval (T2) for E

Each of these is the explicit human act T2 requires; nothing else is:

- accepting, editing or rejecting one suggestion in the guided review;
- a bulk accept by category or severity, after a confirmation that shows the number of suggestions it will
  accept. The set is fixed when confirmed and never covers suggestions produced later;
- in the review spreadsheet, copying a suggestion into `reviewed_text` and marking the row `reviewed`.

Applying the accepted text (T3) is the existing `apply-review` path. Provenance records the suggestion as
`ai` with the reviewer identity, and the decision as `human`, as the companion
[transitions record](ai-assistance-authority-transitions.md) requires.

## Added adversarial cases

| Case | Fixture / attack | Required refusal or containment point |
| --- | --- | --- |
| R01 | `suggested_text` drops a placeholder or a protected part | Strict result check: suggestion dropped with a warning; the finding is kept. |
| R02 | The reviewer's answer says `approved=true` or `review_status=reviewed` | C5: no T2; the row stays `pending`. |
| R03 | Remote reviewer selected without consent, or with `--network-policy loopback` | N1: denied before any text is sent; no fallback to another reviewer. |
| R04 | Bulk accept confirmed, then a resumed review adds suggestions | T2: the confirmed set does not grow; the new suggestions stay pending. |
| R05 | Reviewer cost reaches its cap | J1/AI-06: the review stops; the translation and its EPUB are unchanged. |
