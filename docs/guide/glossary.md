# Glossary

## File format

A glossary accepts the simple format of term pairs, kept for compatibility:

```json
{
  "Game Loop": "game loop",
  "Observer": "Observer"
}
```

It also accepts explicit rules per term:

```json
{
  "Game Loop": {
    "rule": "translate",
    "translation": "game loop",
    "required": true
  },
  "Observer": {
    "rule": "preserve",
    "required": true
  },
  "AntiPattern": {
    "rule": "forbidden"
  }
}
```

- **`translate`** sets a preferred translation.
- **`preserve`** keeps a standardised term in the final text.
- **`required: true`**, on `translate` or `preserve` rules, means the expected term must appear in the
  translated output.
- **`forbidden`** marks terms that must not appear in the output.
- **`case_sensitive: true`**, on any rule, requires exact letter case. The default is false.

## Matching rules

Rules match the original translated text, including text reused from cache. Longer terms
take priority over shorter overlapping terms; entry order breaks equal-length ties.
Each span is replaced at most once: with `{"cat": "dog", "dog": "cão"}`,
`the cat and the dog` becomes `the dog and the cão`. Replacement text is never
processed by another rule. Required and forbidden terms are checked in the final output.

Matching uses Unicode word guards at both ends: an adjacent letter, digit or underscore
prevents a match. `cat` matches `(cat)` but not `catapult`, `cat2` or `_cat`.
Accents matter: `café` does not match `cafe`. Unicode normalization is not performed,
so composed and decomposed accents are distinct. Case is ignored by default using
Python's Unicode case-insensitive matching. Replacements retain the existing adaptation:
an uppercase match produces uppercase output; an initial-capital match capitalizes
the first replacement character. This adaptation also applies to case-sensitive rules.

To keep `US` from matching the pronoun `us`, edit your JSON entry to use:

```json
{"US": {"rule": "translate", "translation": "EUA", "case_sensitive": true}}
```

Use the advanced `--glossary` option or select that edited file in the catalog. The guided
editor creates case-insensitive entries; it retains sensitivity on other existing entries.
Case sensitivity also applies to required and forbidden checks. Entries differing only
by letter case, such as `Rome` and `rome`, are refused on load/save with
`duplicate-case-term` unless every one of them is case-sensitive, since otherwise one of them
could never apply. Remove or consolidate the duplicates, or mark each of them
`case_sensitive`; diagnostics do not include the terms.
Existing glossaries keep their output except for chained replacements. Their effective
references remain unchanged. Final-output identities use post-processing version 2;
raw provider cache entries remain reusable without translating them again.

When a glossary is used, the final report counts how many `translate` and `preserve` applications
happened, including in texts that came from the cache. It also warns about required terms that are
missing and forbidden terms found in the output.

## Using a glossary

**In common mode**, run `uv run ayvu` and choose `Glossaries` to create or edit a glossary through the
guided flow. To create one, Ayvu asks for the original term, lets you enter a preferred translation or keep
the term untranslated, shows a preview, validates the content, and saves the JSON to:

```text
$XDG_CONFIG_HOME/ayvu/glossaries
```

When `XDG_CONFIG_HOME` is not set, the fallback is:

```text
~/.config/ayvu/glossaries
```

If glossaries are saved, the guided translation flow lets you choose one before confirming the EPUB output.

The guided catalog has these limits:

- up to 1,000 JSON files, each up to 1 MiB;
- up to 10,000 entries per file;
- terms up to 1,024 characters and translations up to 4,096 characters;
- the saved JSON is also limited to 1 MiB.

Files that are invalid, too large, symbolic links or files with several hard links cannot be selected:
choose another glossary, or fix the file outside the guided flow. An edit is refused if the file changed
after it was opened; open it again in that case. Glossary contents and names are private. These rules apply
to the managed catalog; explicit `--glossary` paths are still read by the existing advanced loader.

**In developer mode**, start from the example file:

```bash
cp glossary.example.json glossary.json

uv run ayvu translate book.epub \
  --output book-pt.epub \
  --glossary glossary.json
```

The local `glossary.json` and private glossaries are ignored by Git, so personal preferences and private
content are never committed.

## One glossary per translation

Each translation uses at most one active glossary: the file given in `--glossary`, the glossary associated
with the profile, or none. Ayvu does not accept several `--glossary` options in one run. This avoids silent
conflicts between files, such as a term marked for translation in one glossary and for preservation or
prohibition in another.

If the need grows, the planned direction is glossaries by rule rather than generic stacking: a file could
declare that all its terms are `translate`, `preserve` or `forbidden`, which saves repetition in large
glossaries. Even then, priority, conflict and report rules must be defined first.

## Protected terms

Before sending each segment to the translator, Ayvu protects special terms: URLs, file paths, terminal
commands, versions such as `v1.2.0`, inline code between backticks, placeholders and simple technical
identifiers. These terms are restored before the raw translation is saved to the cache;
the glossary is applied afterwards, including when that raw text is reused.

Ordinary prose is never protected. A terminal command counts only at the start of a line, or when its first
argument looks technical (an option, a path or a file name), and it stops at the end of the sentence: "she loved
poetry and music" is translated, `poetry install --no-root` is kept. A prompt sign (`$`, `#`, `>`) counts only at
the start of a line followed by a command, so `$5` and `#1` are prose. An all-capitals word is kept as an acronym
(`NASA`), but not inside an all-capitals phrase such as a heading (`CHAPTER ONE`). Words joined by a slash
(`and/or`, `input/output`, `pre-training/fine-tuning`) are prose too: only a path with a file name, a digit, an
underscore, a leading `/`, `./` or `~/`, or four or more parts is kept.

Names (`NVIDIA`, `OpenAI`, `ChatGPT`) and acronyms are masked only for a translator without a language model, such
as LibreTranslate. An AI translator (Claude, OpenAI, Ollama) sees them as written, so it can put them where the
target language wants them (`NVIDIA’s tools` becomes `as ferramentas da NVIDIA`), and knows a heading word in
capitals (`DATA`, `NOTE`) from an acronym. For an AI translator, Ayvu checks only what may never change: links,
code, paths, commands and the book's markup.
