"""The guided style screen (#419), after the work profile offer and before an LLM translation of a book.

A book whose reader already chose a style says which and goes on. Otherwise the screen asks how the book should be
translated, may show two passages of it in the three styles (checked by the LLM review, at the reader's cost), and
saves the answer: 1, 2 or 3, a note, or both. An empty answer, a refusal or a Ctrl+C on the samples keeps the
balanced style without saving anything. LibreTranslate has no style: its "glossary only" notice came with the
profile offer, so the screen says nothing more.
"""
from __future__ import annotations

import typer

from ....composition.cli import translation_style_commands
from ....kernel import UserMode
from ....projects import ProjectError
from ....translation import BookRefused
from .. import settings
from ..commands.translation_style import StyleContext, samples, save_style
from ..render import console
from ..translation_style_view import KEYS, LABELS, NUMBERS, QUESTION, describe, offered_styles

ANSWER_HELP = "Responda 1, 2 ou 3, uma nota, ou os dois (por exemplo: 1 diálogos com travessão). Enter mantém o 2."


def parse_answer(text: str) -> tuple[str | None, str | None]:
    """``(style, note)`` from an answer: an optional leading 1, 2 or 3, then the note, if any."""
    answer = text.strip()
    head, _, rest = answer.partition(" ")
    if head.rstrip(",.;:") in KEYS:
        return KEYS[head.rstrip(",.;:")], rest.strip() or None
    return None, answer or None


def offer_translation_style(config, epub_path, selected, target: str) -> None:
    commands = translation_style_commands(settings._processing_dir(config))
    if commands.glossary_only(selected.translator):
        return
    try:
        key = commands.key(epub_path, target)
        stored = commands.choice(key)
    except (BookRefused, ProjectError):
        return  # the translation's own checks report an unreadable book or folder
    if stored is not None:
        console.print(f"Estilo de tradução deste livro: {describe(stored.choice)}.")
        return
    context = StyleContext(UserMode.COMMON, epub_path, commands, key, selected, config)
    console.print(f"[bold]{QUESTION}[/bold]")
    offered = tuple(LABELS)
    if typer.confirm("Ver antes dois trechos do livro traduzidos nos três estilos? São seis traduções e as suas "
                     "revisões, com o modelo do tradutor.", default=False):
        offered = _samples(context) or offered
    _choose(context, offered)


def _samples(context: StyleContext) -> tuple[str, ...] | None:
    """The styles the samples offer, or None when there were none to show."""
    try:
        run = samples(context, source=None, timeout=30.0, dry_run=False, max_cost=None, network_policy=None)
    except typer.Exit:
        return None
    if run.interrupted:
        return None
    return offered_styles(run) or None


def _choose(context: StyleContext, offered: tuple[str, ...]) -> None:
    for style in offered:
        console.print(f"[{NUMBERS[style]}] {LABELS[style]}")
    while True:
        style, note = parse_answer(typer.prompt(ANSWER_HELP, default="", show_default=False))
        if style is None and note is None:
            console.print("Nenhum estilo foi salvo: a tradução segue no estilo Equilibrado.")
            return
        if style is not None and style not in offered:
            console.print(f"{LABELS[style]} não é oferecido para este livro. Escolha entre "
                          f"{', '.join(NUMBERS[item] for item in offered)}.")
            continue
        try:
            save_style(context, style, note)
        except typer.Exit:
            continue  # the refusal was shown; the reader answers again
        return
