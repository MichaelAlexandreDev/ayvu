"""The guided offer of a work profile (#418), before an LLM translation of a book that has no approved profile.

The reader may generate one, see it, and approve, edit or skip it. Skipping, or any failure here, lets the
translation go on without a profile, as before. LibreTranslate gets only the notice that it follows the glossary.
"""
from __future__ import annotations

import typer

from ....composition.cli import work_profile_commands
from ....kernel import UserMode
from ....projects import ProjectError
from ....translation import BookRefused
from .. import settings
from ..commands.work_profile import ProfileContext, approve, edit, generate
from ..render import console
from ..work_profile_view import GLOSSARY_ONLY, print_profiles

CHOICES = {"a": "approve", "aprovar": "approve", "e": "edit", "editar": "edit", "p": "skip", "pular": "skip"}


def offer_work_profile(config, epub_path, selected, target: str) -> None:
    commands = work_profile_commands(settings._processing_dir(config))
    if commands.glossary_only(selected.translator):
        console.print(f"[yellow]{GLOSSARY_ONLY}[/yellow]")
        return
    try:
        key = commands.key(epub_path, target)
        profiles = commands.show(key)
    except (BookRefused, ProjectError):
        return  # the translation's own checks report an unreadable book or folder
    if profiles.approved is not None:
        return
    context = ProfileContext(UserMode.COMMON, epub_path, commands, key, selected, config)
    if profiles.draft is None:
        console.print("Este livro ainda não tem perfil da obra: gênero, época, narrador, registro, formas de "
                      "tratamento, diálogo e nomes recorrentes, que o tradutor recebe em todo pedido.")
        if not typer.confirm("Gerar o perfil da obra antes de traduzir?", default=False):
            return
        try:
            generate(context, source=None, timeout=30.0, dry_run=False, max_cost=None, network_policy=None)
        except typer.Exit:
            console.print("A tradução segue sem perfil da obra.")
            return
    else:
        print_profiles(profiles, target)
    _decide(context)


def _decide(context: ProfileContext) -> None:
    while True:
        choice = CHOICES.get(typer.prompt("Aprovar (a), editar (e) ou pular (p)?", default="p").strip().lower())
        try:
            if choice == "approve":
                approve(context)
                return
            if choice == "edit":
                edit(context)
                continue
        except typer.Exit:
            continue  # the refusal was shown; the reader chooses again
        if choice == "skip":
            console.print("Perfil não aprovado: a tradução segue sem perfil da obra.")
            return
        console.print("Escolha a, e ou p.")
