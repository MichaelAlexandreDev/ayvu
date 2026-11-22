"""ai-review: an LLM reviews a review package's machine translation into a new version 3 package (#384)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.table import Table

from ....composition.cli import default_ai_review_output, publish_cli_report, run_ai_review
from ....kernel import UserMode
from ....network import NetworkPolicy
from ....review import AiReviewError
from ....translation import PreflightError
from .. import settings
from ..ai_review_report import NOTHING_APPLIED, estimate_report_rows, markdown, review_rows, stopped_lines
from ..options import DEFAULT_CACHE_PATH, NETWORK_POLICY_HELP, _invocation_max_cost, _invocation_remote_consent
from ..options import _selected_network_policy
from ..render import _print_expected_error, console

REVIEWER_HELP = ("The reviewer, as <provider>:<model>: ollama:<installed model>, anthropic:<model id> or "
                 "openai:<model id>. LibreTranslate cannot review.")


def ai_review(
    ctx: typer.Context,
    epub_path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True,
                                     help="Original EPUB of the translation the package came from."),
    review_csv: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True,
                                      help="Review package (v2, or a v3 written by an earlier LLM review). Only read."),
    reviewer: str = typer.Option(..., "--reviewer", help=REVIEWER_HELP),
    output: Optional[Path] = typer.Option(None, "--output", "-o",
                                          help="Version 3 package to write. Defaults to <package>-ai-review.csv."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Allow replacing an existing output package."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Estimate the review's tokens and cost; send nothing."),
    glossary_path: Optional[Path] = typer.Option(None, "--glossary", help="Optional JSON glossary the reviewer follows."),
    cache_path: Path = typer.Option(DEFAULT_CACHE_PATH, "--cache", help="SQLite cache path, shared with translation."),
    url: Optional[str] = typer.Option(None, "--url", help="Reviewer base URL; defaults to the provider's own."),
    timeout: float = typer.Option(30.0, "--timeout", help="Reviewer HTTP timeout in seconds."),
    report_path: Optional[Path] = typer.Option(None, "--report", help="Also write the report as Markdown here."),
    network_policy: Optional[NetworkPolicy] = typer.Option(None, "--network-policy", help=NETWORK_POLICY_HELP),
) -> None:
    """Review a translation with an LLM. Its findings and suggestions are written to a new package, never applied."""
    review_with_ai(ctx.obj.get("mode", UserMode.DEVELOPER), epub_path, review_csv, reviewer, output, overwrite,
                   dry_run, glossary_path, cache_path, url, timeout, report_path, network_policy)


def review_with_ai(mode: UserMode, epub_path: Path, review_csv: Path, reviewer: str, output: Optional[Path],
                   overwrite: bool, dry_run: bool, glossary_path: Optional[Path], cache_path: Path,
                   url: Optional[str], timeout: float, report_path: Optional[Path],
                   network_policy: Optional[NetworkPolicy]) -> None:
    """The review itself, shared by the command and the guided menu (#385)."""
    config = settings._load_existing_config_or_default()
    try:
        run = run_ai_review(
            epub_path=epub_path, package_path=review_csv, output_path=output or default_ai_review_output(review_csv),
            reviewer=reviewer, processing_dir=settings._processing_dir(config), cache_path=cache_path,
            glossary_path=glossary_path, overwrite=overwrite, dry_run=dry_run, url=url, timeout=timeout,
            network_policy=_selected_network_policy(network_policy), remote_consent=_review_consent,
            max_cost=_invocation_max_cost.get(), prices=config.prices, translator_settings=config.translator_settings)
    except PreflightError as error:
        _print_expected_error(error.summary, error.next_step, mode, detail=error.detail or "")
        raise typer.Exit(code=1) from None
    except AiReviewError as error:
        _print_review_failure(error.code, mode)
        raise typer.Exit(code=1) from None
    if run.stopped is not None:
        for line in stopped_lines(run):
            console.print(line)
        raise typer.Exit(code=1)
    rows = estimate_report_rows(run) if run.estimate is not None else review_rows(run)
    _print_table("LLM review estimate" if run.estimate is not None else "LLM review report", rows)
    if run.estimate is None:
        console.print(NOTHING_APPLIED)
        console.print(f"[green]Review package with suggestions saved to:[/green] {run.output}")
    if report_path is not None:
        console.print(f"[green]Report saved to:[/green] {publish_cli_report(report_path, markdown(run))}")


def _print_table(title: str, rows: list[tuple[str, str]]) -> None:
    table = Table(title=title)
    table.add_column("Metric")
    table.add_column("Value")
    for name, value in rows:
        table.add_row(name, value)
    console.print(table)


def _review_consent(notice) -> bool:
    """The project's remote consent (#379), asked in plain words: a review also sends the machine translation."""
    selected = _invocation_remote_consent.get()
    if selected is not None:
        return selected
    hosts = ", ".join(host.rsplit(":", 1)[0] for host in notice.hosts)
    console.print(f"[bold]LLM review with {notice.provider}[/bold]")
    console.print("The book's visible text, its machine translation and your glossary terms will leave this computer, "
                  f"over HTTPS, to {hosts}.")
    console.print("File names, folders and settings are not sent. The API key is read from the environment and never saved.")
    console.print(f"Provider's retention claim: {notice.retention_claim}")
    console.print("This is the same consent a translation with this provider asks for; 'ayvu consent revoke "
                  "<book.epub>' removes it.")
    return typer.confirm(f"Send this book's text to {notice.provider}?", default=False)


_FAILURES = {
    "review_file_exists": ("The output package already exists.", "Use --overwrite or choose another path with --output."),
    "output_is_input": ("The output would replace the input package or the book.", "Choose another path with --output."),
    "legacy_reexport_required": ("A v1 review CSV cannot be reviewed.",
                                 "Export a v2 package with translate --review-output and review that one."),
    "review_in_progress": ("Another LLM review of this book is running.", "Wait for it to end, then try again."),
}


def _print_review_failure(code: str, mode: UserMode) -> None:
    summary, step = _FAILURES.get(code, (
        "The review package could not be reviewed. Nothing was sent.",
        "Confirm the package belongs to this book and its current translation, then try again."))
    _print_expected_error(summary, step, mode, detail=code)
