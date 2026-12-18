# AI review

An LLM can read a translation Ayvu already made and point out what looks wrong: a mistranslation, an
omission, an addition, a terminology slip, a fluency or a style problem. Its findings and, when it has
one, a corrected translation land in a new review package, next to the machine translation. **Nothing is
applied automatically**: the published EPUB stays the machine translation until a person accepts a
suggestion and runs `apply-review`.

```bash
uv run ayvu translate book.epub --target pt --review-output book-review.csv
uv run ayvu ai-review book.epub book-review.csv --reviewer ollama:qwen2.5:7b
```

The second command writes `book-review-ai-review.csv` (or `--output`). It never changes the input package,
the machine translation, the translation cache or any EPUB.

## Choosing the reviewer

`--reviewer <provider>:<model>` names an LLM translator: `ollama:<installed model>`, `anthropic:<model id>`
or `openai:<model id>`. It is chosen independently of the translator, so Claude can review a LibreTranslate
or Ollama translation, or the reverse. LibreTranslate cannot review. The reviewer's other settings, such as
the reasoning effort, come from `translator_settings.<provider>`, as in a translation.

Ollama runs on this computer and costs nothing. Anthropic and OpenAI need `--network-policy remote`, their
API key in the environment and the project's consent, exactly as a translation with them does (see
[Translating with Claude](claude.md) and [Translating with OpenAI](openai.md)).

## What is sent

Every unit with visible text is reviewed, except the rows a person already marked `reviewed` in the input
package. For each unit the reviewer receives, as data in a JSON message and never as instructions:

- the source text and its machine translation, with Ayvu's placeholders for the book's markup;
- the glossary rules whose term matches the source or machine translation with the glossary’s word boundaries and
  case sensitivity (`--glossary`);
- the source text of the unit before and after it, for reference.

File names, folders and settings are not sent. For a remote reviewer this is the same consent a translation
asks for (the book's visible text, which includes its machine translation); the first remote review of a
project asks once, in plain words, and records the answer. In developer mode pass `--consent-remote`, or the
review is refused before any text is sent. `ayvu consent revoke book.epub` removes it.

## What it costs

`--dry-run` estimates the review's calls, tokens and cost on this computer, with zero requests and no
consent, as the [translation estimate](usage-and-cost.md) does. A review's usage is recorded in the book's
project as `operation = review`, apart from the translation's, and the report shows it. `--max-cost` caps
the review on its own: a request whose worst case would pass the cap is not sent, the review stops, nothing
is written, and the translation and its EPUB stay as they are.

Every review is cached in the translation cache's file, under its own entries: the same reviewer, model,
prompt, settings, source, machine translation and glossary are never paid for twice. Running the command
again, after a stop at the cap or with `--overwrite`, reuses what was already reviewed.

## Reading the package

The output is a version 3 review package: the 15 columns of version 2 plus five informative ones.

| Column | Meaning |
| --- | --- |
| `ai_finding` | `none`, `mistranslation`, `omission`, `addition`, `terminology`, `fluency` or `style`; empty when the unit was not reviewed |
| `ai_severity` | `minor`, `major` or `critical`; empty for `none` |
| `ai_suggestion` | The reviewer's corrected translation, with the same `__AYVU_REVIEW_PART_...__` markers; may be empty |
| `ai_reason` | The reviewer's short reason; or, when the unit has no finding, Ayvu's code saying why (`ayvu:provider_refusal`) |
| `ai_suggestion_fingerprint` | The SHA-256 of the suggestion, so a later step can prove a person accepted it unchanged |

`reviewed_text` still starts as the machine translation and `review_status` as `pending`. To accept a
suggestion, copy it into `reviewed_text` and mark the row `reviewed`; then apply the package:

```bash
uv run ayvu apply-review book.epub book-review-ai-review.csv
```

`apply-review` accepts version 2 and version 3 packages and never applies an `ai_*` column by itself.

## When a suggestion is dropped

A suggestion passes the same strict check as a translation: every markup placeholder, once and in order,
and the protected parts of the source, such as URLs. One that fails is dropped with a warning in the
report, and its finding stays. A refusal, an invalid answer or a failed call leaves that unit without a
finding and with Ayvu's code in `ai_reason`; it never changes the translation. A reviewer's answer that
tries to approve a row or mark it reviewed is not a review: the row stays pending.

## The report

The terminal and, with `--report report.md`, a Markdown file show the units reviewed (and how many came
from the cache), the units skipped, the findings by category and severity, the suggestions written and
dropped, the units not reviewed and why, and the reviewer's usage and cost. The report holds counts and
codes only, never book text.

## Accepting, editing or rejecting suggestions

Nothing in the package is applied by itself. You decide, and each decision marks the row `reviewed`:

| Decision | `reviewed_text` becomes | Recorded by `apply-review` as |
| --- | --- | --- |
| Accept | the suggestion | AI-suggested, human-approved (`human_accepted_ai_suggestion`) |
| Edit | your text | human-edited (`human_edit_validated`) |
| Reject | the machine translation | the machine translation kept by a person (`human_kept_machine`) |

Rejecting a suggestion is not the `rejected` status: that status stops the whole package. A row you do not
decide stays `pending` and keeps the machine translation.

**Guided.** In the main menu choose "Revisão" (option 7). "Revisar com IA" picks the reviewer (provider and
model; the translator's model for that provider is offered as the default, and the reviewer is never saved, so
choosing it cannot change your translator) and runs `ai-review`. "Revisar as
sugestões" opens a package and goes through the pending suggestions one by one: accept, edit, reject, skip or
quit. An edit that loses a `__AYVU_TAG_n__` mark, adds one, reorders them or changes a protected part is refused
with the reason, and nothing is saved. The same option works in bulk by finding and severity, with a confirmed
count. "Gerar o EPUB revisado" runs `apply-review`.

**In bulk, from the command line.**

```bash
uv run ayvu ai-review-accept book-review-ai-review.csv --finding terminology --severity major
```

It counts the pending rows with a suggestion that match, shows the count and asks you to confirm; `--yes`
confirms without asking, for scripts. Rows you already decided are never touched, and the set is fixed when you
confirm: a suggestion added to the file later is not in it.

**Progress is the package.** Each decision rewrites the package atomically (a temporary file in the same
folder, then a replace), and the first one keeps a copy of the original next to it as `<package>.bak`. The file
stays a valid version 3 package with the same identity, so stopping and resuming is opening it again, and
`apply-review` accepts it.

**Who suggested, who approved.** `apply-review` records "AI-suggested, human-approved" only when the accepted
text is exactly the suggestion and this project's own `ai-review` recorded that suggestion for that unit; the
record names the reviewer. Editing the `ai_*` columns in a spreadsheet cannot forge it: such a row counts as a
human edit. The approval time is when you ran `apply-review`.

Not yet: turning accepted suggestions into approved translation memory (no command approves memory entries
today, so it needs its own flow), and the evaluation harness that compares a translation alone with a reviewed
one (AI-04, #378).
