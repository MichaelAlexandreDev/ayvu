# Managed glossary catalog

## Ownership and authorization

The guided glossary catalog is a local capability supplied by composition to
`knowledge.glossary.catalog` through a repository. References identify catalog entries;
they do not authorize a root or grant access to arbitrary paths. Presentation
owns names, prompts, previews, confirmations and deliberate path display. The
explicit advanced `--glossary` loader and profile paths remain separate from
this catalog and keep their existing behavior.

## Limits

`GlossaryLimits` bounds the catalog to 1,000 JSON files and each UTF-8 input or
canonical serialized output to 1 MiB. A glossary may contain at most 10,000
entries, with terms of at most 1,024 Unicode code points and translations of at
most 4,096. Simple string translations and the existing advanced rules are
accepted. Unsupported fields and invalid content are rejected as a whole. A
catalog above the file limit fails before parsing content. Entries that are
invalid, oversized, symbolic links, or files with multiple hard links are
represented as metadata statuses and cannot be read as content.

## Revisions and publication

The local adapter uses descriptor-relative operations and refuses links in the
managed catalog. Creation uses an exclusive destination operation under a
cross-process lock. Under that lock, the catalog is listed through a
directory handle opened at that moment, so aliases created by another process are
seen even on overlayfs, where an older handle can list stale entries. Editing checks a revision derived from the source bytes and
observed identity/version metadata. A changed or replaced file causes a stale
revision failure. If desired canonical bytes are already current and the revision
matches, the adapter returns `already-current` without rewriting. An external
byte-identical replacement with changed observable identity/version is stale. No
history can be inferred when both bytes and every observed identity/version field
are restored exactly.

An update revalidates the bytes, identity and revision under the lock immediately
before an atomic rename, which is the lock-scoped same-object revalidation the issue
allows. Two cooperating updates cannot both win. A process that ignores the lock could
still swap the file between that last check and the rename, because POSIX has no
conditional rename; that residual window is accepted. The directory is synced before
the rename, so a directory that cannot sync fails with the file untouched; if the sync
after the rename fails, the previous bytes are restored on a best-effort basis and the
operation returns failure. Creation writes a restricted temporary file and uses
exclusive publication, and the file and directory are synced.
Cancellation is checked before filesystem work and publication.
NFC/case-folded names share a conservative collision domain; filesystems may have
additional naming equivalences.

## Privacy and compatibility

Glossary content, names, paths, references, revisions, digests and file identity
metadata are sensitive correlators. Results hide their values in default repr;
normalized failures contain codes rather than the original filesystem or parser
exception. Presentation may show local names and paths to the interactive user.
These use cases perform no provider, cache, translation-memory or network work.

## Matching and identity (#456)

`knowledge.glossary.matching` owns the term pattern (word guards and case). Applying the glossary uses it, and so does
the public `term_occurs_in`, with which the AI review selects its glossary hints (#458).

Rules select non-overlapping spans of the original text, in descending term length
and then entry order. Replacements are assembled once and never matched again.
Usage counts selected spans; required and forbidden checks scan the final output.
Each term has Unicode word guards (`(?<!\w)` and `(?!\w)`): letters, digits and
underscores prevent a match at either edge. Accents are significant; no Unicode
normalization or accent folding takes place. Existing replacement case adaptation
is retained, including for case-sensitive entries.

Every rule accepts an optional boolean `case_sensitive`, defaulting to false.
True uses exact case for matching and final-output checks. False uses Python's
Unicode `re.IGNORECASE`. Case-fold-equivalent terms in one glossary are refused
with the bounded code `duplicate-case-term` unless every one of them is case-sensitive (whatever
their rule kinds), since a case-insensitive one would leave another unable to apply.
Catalog validation and explicit loading/saving enforce this rule without reporting
the terms in the duplicate diagnostic.

D9 implementation decision for #456 (maintainer acceptance deferred to PR review):
raise the `post_processing` stage from version 1 to 2. Raw provider text and its
v2 cache identity stay reusable; the post-processing fingerprint changes so final
outputs cannot claim the old semantics. No stored data is rewritten. Effective
glossary references retain their existing canonical payload when sensitivity is
false or absent; only true adds `case_sensitive: true` to the entry's identity.
Native provider terminology therefore gets a different identity when sensitivity
changes. The pipeline revision and persisted identity schema remain unchanged.

The patterns of the ordered rules and of their required output are compiled on first use and kept on the glossary
instance, so the cost per unit follows the text (#457). They are not part of the glossary's value or of its effective
reference; matching and cache identities are unchanged.

## Enforced contracts

- [`tests/knowledge/glossary/test_glossary_catalog_commands.py`](../../../tests/knowledge/glossary/test_glossary_catalog_commands.py)
- [`tests/knowledge/glossary/test_glossary_catalog_publication.py`](../../../tests/knowledge/glossary/test_glossary_catalog_publication.py)
