"""ai-review-accept: accept the LLM review's suggestions in bulk, after a confirmed count (#385)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from ....composition.cli import open_review_progress
from ....kernel import UserMode
from ....review import ReviewExchangeError
from ..render import _print_expected_error, console

FINDINGS_HELP = "Only suggestions with this finding (mistranslation, omission, addition, terminology, fluency, style). Repeatable."
SEVERITIES_HELP = "Only suggestions with this severity (minor, major, critical). Repeatable."

_FAILURES = {
    "ai_review_package_required": ("This package has no LLM review.", "Run ayvu ai-review first; it writes a version 3 package."),
    "invalid_ai_filter": ("Unknown finding or severity.", "Use the values listed by --help."),
}


def ai_review_accept(
    ctx: typer.Context,
    review_csv: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True,
                                      help="Version 3 review package written by ayvu ai-review. Decisions are saved in it."),
    finding: Optional[list[str]] = typer.Option(None, "--finding", help=FINDINGS_HELP),
    severity: Optional[list[str]] = typer.Option(None, "--severity", help=SEVERITIES_HELP),
    yes: bool = typer.Option(False, "--yes", help="Confirm the shown count without asking, for scripts."),
) -> None:
    """Accept the pending suggestions that match, as your decision. A confirmed count; nothing else changes."""
    mode = ctx.obj.get("mode", UserMode.DEVELOPER)
    try:
        progress = open_review_progress(review_csv)
        unit_ids = progress.matching(finding or (), severity or ())
        if not unit_ids:
            console.print("No pending suggestion matches. Nothing was changed.")
            return
        console.print(f"{len(unit_ids)} pending suggestion(s) match. Accepting them marks each row as reviewed with "
                      "the suggested text; nothing is applied until you run apply-review.")
        if not yes and not typer.confirm(f"Accept these {len(unit_ids)} suggestion(s)?", default=False):
            console.print("Nothing was changed.")
            return
        # The set shown above is the set accepted: a suggestion written after this point is not in it.
        accepted = progress.accept(unit_ids)
    except ReviewExchangeError as error:
        summary, step = _FAILURES.get(error.code, ("The review package could not be read or saved.",
                                                    "Confirm it is an intact version 3 package, then try again."))
        _print_expected_error(summary, step, mode, detail=error.code)
        raise typer.Exit(code=1) from None
    console.print(f"[green]{accepted} suggestion(s) accepted and saved in:[/green] {review_csv}")
    console.print(f"A copy of the original is kept as {review_csv.name}.bak. Run apply-review to publish the EPUB.")
