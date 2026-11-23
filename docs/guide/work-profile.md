# Work profile

An LLM translator sees one chapter at a time and knows nothing else about the book: not its period, its
narrator, its register, how its characters address each other, nor whether dialogue should use quotation
marks or the em dash. A **work profile** is a short description of the book that you check and approve once.
Every LLM translation request of that book then carries it, so the chapters agree with each other.

The profile describes the book; it never chooses a translation style. It holds:

- the genre, and the period and setting;
- the narrator's voice and the register;
- the forms of address and how to render them in the target language;
- the dialogue convention: `quotes` or `em_dash`, an explicit choice;
- recurring names and terms, each to `keep` or `translate`, with a short note;
- a few short descriptive notes.

Every field is written in the target language. A work profile is not one of the translation profiles in
`config.json` (see [Configuration](configuration.md)), which select settings.

## The `perfil` command

```bash
uv run ayvu --consent-remote perfil book.epub --translator anthropic --network-policy remote --generate --dry-run
uv run ayvu --consent-remote perfil book.epub --translator anthropic --network-policy remote --generate
uv run ayvu perfil book.epub
uv run ayvu perfil book.epub --edit
uv run ayvu perfil book.epub --approve
```

| Option | What it does |
| --- | --- |
| (none) | Shows the approved profile and the draft, if any |
| `--generate` | The configured translator model reads a sample of the book and writes a **draft** |
| `--generate --dry-run` | Estimates the request's tokens and cost; nothing is sent and nothing is saved |
| `--generate --max-cost 0.05` | Refuses the request if its worst case would cost more than the cap |
| `--edit` | Opens the draft (or else the approved profile) in `$VISUAL` or `$EDITOR`, as JSON |
| `--approve` | Approves the draft: from now on every LLM translation of the book sends it |
| `--clear` | Removes the book's draft and approved profile |

`--target` names the language the profile is written in (by default `default_target_language`), and a
profile belongs to one book and one target language. `--translator`, `--model`, `--url`, `--timeout` and
`--network-policy` choose the model as `translate` does.

A draft is never sent. Generating again writes a new draft and keeps the approved profile until you approve
the new one. An edit is checked when the editor closes: a field that breaks the format, a value that is too
long, or a `dialogue_convention` other than `quotes` or `em_dash` is refused with the field named, and what
was saved stays as it was.

## What is sent to write it

The sample is the beginning of the book plus passages spread across its chapters, about 6,000 tokens of the
visible text that `ayvu extract` reads, with the title and authors from the book's metadata. They travel as
data, never as instructions, in one request with its own versioned prompt and strict answer format. A refusal,
an answer cut short by the length limit or an answer outside the format saves nothing and says why, without
quoting the book.

With Ollama the sample stays on this computer. With Anthropic or OpenAI it leaves it, under the same rules as a
translation: `--network-policy remote`, the API key in the environment and the project's consent, asked once in
plain words (in developer mode, `--consent-remote`). `--max-cost` applies to this request alone, and the report
shows its tokens and cost.

## In translations

Once approved, the profile goes with every LLM translation request of the book (Ollama, Anthropic and OpenAI),
as data under `work_profile`, with a prompt rule that tells the model to keep the translation consistent with it
and that it is reference only. The profile's digest is part of the cache identity: changing the approved profile
translates the book again, and keeping it reuses the cache. The book's [translation style](translation-style.md)
goes with every request too, with or without a profile.

**LibreTranslate has no profile.** It follows only the [glossary](glossary.md); `ayvu perfil` and the guided
screen say so.

## Guided mode

Before an LLM translation of a book that has no approved profile, the guided translation offers to write one,
shows it and asks you to approve (`a`), edit (`e`) or skip (`p`) it. Skipping translates without a profile. The
[style screen](translation-style.md#guided-mode) comes next.

## Privacy

The profile is private book data. It is saved in the processing folder, under `work-profiles/`, and never goes
to a log, a report or provenance; only its digest may appear there. See also [Usage, cost and the cost
cap](usage-and-cost.md) and [HTTP network policy](network-policy.md).
