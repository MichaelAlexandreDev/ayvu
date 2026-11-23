"""perfil --style, --style-note and --samples: the translation style of a book (#419).

``--style`` and ``--style-note`` save the reader's choice in the book; every LLM translation of the book sends it.
``--samples`` shows two passages of the book translated in the three styles, each checked by the LLM review, so
the reader can choose; ``--dry-run`` only estimates them. Samples are never saved or cached.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import NoReturn

import typer

from ....composition.cli import translation_style_commands
from ....projects import ProjectError
from ....translation import BookRefused, PreflightError
from .. import settings, translate_options
from ..options import _invocation_max_cost, _selected_network_policy
from ..render import _print_content_failure, _print_expected_error
from ..translation_style_view import (
    print_choice, print_estimate, print_interrupted, print_samples, print_saved, samples_consent,
)


@dataclass(frozen=True, repr=False)
class StyleContext:
    """The book, the folder its choice lives in, and the translator that would translate it."""

    mode: object
    epub_path: object
    commands: object
    key: object
    selected: object
    config: object

    def __repr__(self) -> str:
        return "StyleContext()"


def style_context(profile) -> StyleContext:
    """The style context of a book whose profile context (``commands.work_profile.ProfileContext``) is known."""
    commands = translation_style_commands(settings._processing_dir(profile.config))
    return StyleContext(profile.mode, profile.epub_path, commands, profile.key, profile.selected, profile.config)


def _exit(summary: str, step: str, mode, detail: str = "") -> NoReturn:
    _print_expected_error(summary, step, mode, detail=detail)
    raise typer.Exit(code=1)


def _store_failure(error: ProjectError, mode) -> NoReturn:
    _exit("Não foi possível ler ou gravar o estilo de tradução deste livro.",
          "Verifique as permissões da pasta de processamento e tente de novo.", mode, detail=str(error))


def show_choice(context: StyleContext) -> object | None:
    try:
        stored = context.commands.choice(context.key)
    except ProjectError as error:
        _store_failure(error, context.mode)
    print_choice(stored, context.key.target)
    return stored


def save_style(context: StyleContext, style: str | None, note: str | None) -> object:
    try:
        stored = context.commands.save_choice(context.key, style, note)
    except PreflightError as error:
        _exit(error.summary, error.next_step, context.mode, error.detail or "")
    except ProjectError as error:
        _store_failure(error, context.mode)
    print_saved(stored, context.key.target)
    return stored


def samples(context: StyleContext, *, source: str | None, timeout: float, dry_run: bool, max_cost: int | None,
            network_policy) -> object:
    """Shows the samples, or estimates them. A refusal exits with code 1; a Ctrl+C is reported and returned."""
    selected, config, mode = context.selected, context.config, context.mode
    resolved_source, _inferred = translate_options._resolve_source_language(source, context.epub_path, mode=mode)
    try:
        run = context.commands.samples(
            epub_path=context.epub_path, translator=selected.translator,
            model=selected.config.translator_models.get(selected.translator), source=resolved_source,
            target=context.key.target, url=selected.url, timeout=timeout,
            network_policy=_selected_network_policy(network_policy), remote_consent=samples_consent,
            max_cost=max_cost if max_cost is not None else _invocation_max_cost.get(), prices=config.prices,
            translator_settings=config.translator_settings, dry_run=dry_run)
    except PreflightError as error:
        _exit(error.summary, error.next_step, mode, error.detail or "")
    except BookRefused as refused:
        _print_content_failure(refused.code, mode, context.epub_path)
        raise typer.Exit(code=1) from None
    except ProjectError as error:
        _store_failure(error, mode)
    if run.estimate is not None:
        print_estimate(run)
    elif run.interrupted:
        print_interrupted(run)
    else:
        print_samples(run)
    return run
