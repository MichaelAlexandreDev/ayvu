# Translation style

Two correct translations of the same passage can read very differently: one fluent and current, another close to
the period of the book. No judge can settle that for you, so with an LLM translator you choose how each book is
translated, after reading two of its passages in each style. Ayvu checks every version for errors first, so a
version with a wrong meaning is never shown.

| Style | Number | What it asks the model for |
| --- | --- | --- |
| `fluente` | 1. Fluente e atual | Natural, current language that reads easily, with modern vocabulary and forms of address. Long sentences may be split; every meaning, event, image and nuance is kept, and nothing is summarised or added |
| `equilibrado` | 2. Equilibrado | The original's tone and a light period flavour where it carries meaning, clear and natural, with neither stilted archaisms nor slang. **The default** when you never choose |
| `epoca` | 3. Fiel à época | A formal, literary register, period vocabulary and forms of address (`o senhor`, `a senhora`, and `tu` or `vós` where the original calls for them), the original's rhythm and long periods, still correct and readable |

You may add a **note** in your own words, such as `diálogos com travessão, sem tu` (up to 500 characters). The
model follows it, even over the style and the [work profile](work-profile.md), unless it conflicts with the rules
that keep the book's structure (segment ids, placeholders, the glossary).

## Choosing with `perfil`

```bash
uv run ayvu perfil book.epub --translator ollama --samples --dry-run
uv run ayvu perfil book.epub --translator ollama --samples
uv run ayvu perfil book.epub --style epoca --style-note "diálogos com travessão"
uv run ayvu perfil book.epub
```

| Option | What it does |
| --- | --- |
| `--samples` | Shows two passages of the book, each translated in the three styles and checked |
| `--samples --dry-run` | Estimates the samples' requests and cost; nothing is sent |
| `--samples --max-cost 0.05` | Stops before a request would take the samples' cost past the cap |
| `--style S` | Saves the book's style: `fluente`, `equilibrado` or `epoca` |
| `--style-note "..."` | Saves your note; `--style-note ""` removes it. The part you do not give keeps what was saved |
| (none) | Shows the book's work profile and its style |

The choice belongs to one book and one target language (`--target`), whatever the options of its translations.
`--translator`, `--model`, `--url`, `--timeout` and `--network-policy` choose the model as `translate` does.

## The samples

Ayvu picks two passages from the book's visible text (what `ayvu extract` reads): one **narrative** passage, with
no dialogue, and one **with dialogue**, each of about 100 words or more, from around the first half of the book
rather than its front matter. A short book that has no such passages uses its longest ones instead, and the
screen says so. The styles differ mostly on long passages; on a single sentence they can come out alike.

Each passage is translated in the three styles, with the book's approved work profile when there is one. Every
version then goes to the [AI review](ai-review.md), by the same model as the translator:

- a version with an accuracy finding (`mistranslation`, `omission`, `addition` or `terminology`) rated `major` or
  `critical` is translated once more, with the reviewer's reason sent along; if it still has one, it is not shown;
- style and fluency findings never hide a version: taste is yours;
- a version whose review failed (a refusal, a timeout, the cost cap) is shown marked **não conferida**;
- a style whose versions were all hidden is not offered, and the screen says why.

The samples are six translations and their review, plus at most one more translation and review for each version
with an error. They go through the dry-run estimate, `--max-cost`, the remote consent and the network policy as a
translation does, and their usage is shown under its own operation (`style_samples`). Nothing is saved or cached:
the versions are shown and dropped. Ctrl+C stops the samples, and no further request is sent.

## In translations

Every LLM translation of the book (Ollama, Anthropic and OpenAI) uses its style: the style's fixed text is part
of the translation prompt (revision 3), and the note travels as data under `style_note`. A run uses, in order:

1. the run's own `ayvu --style S --style-note "..." translate book.epub` (root options, like `--max-cost`), which
   are not saved; `--style-note ""` sends no note for that run;
2. the book's choice;
3. `equilibrado`.

The style and the note are separate: `ayvu --style fluente translate ...` keeps the book's note. Both are part of
the cache identity, so changing either translates the book again, and keeping them reuses the cache. Resume a run
started with `--style` with the same option, or its remaining texts follow the book's choice.

**LibreTranslate has no style.** It follows only the [glossary](glossary.md); `ayvu perfil` and the guided screen
say so, and a `--style` given to a LibreTranslate run changes nothing.

## Guided mode

After the work profile offer, the guided translation asks **Como você quer que este livro seja traduzido?** It
can show the samples first. Answer `1`, `2` or `3`, a note, or both (`1 diálogos com travessão`); Enter keeps
`equilibrado` without saving anything. A book whose style was already chosen is not asked again.

## Privacy

The note and the samples are private book data. The choice is saved in the processing folder, under
`translation-styles/`; neither the note nor a sample goes to a log, a report or provenance, only the note's
digest. See also [Usage, cost and the cost cap](usage-and-cost.md).
