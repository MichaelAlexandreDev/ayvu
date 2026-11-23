"""perfil: the work profile of a book (#418), which every LLM translation request of the book carries once approved,
and its translation style (#419).

With no option it shows the profile, its state and the book's style. ``--generate`` writes a draft with the
configured translator model (``--dry-run`` only estimates it), ``--edit`` opens the draft in $EDITOR and checks it
on return, ``--approve`` approves the draft and ``--clear`` removes the book's profiles. ``--style`` and
``--style-note`` save the book's style, and ``--samples`` shows it checked samples (``commands.translation_style``).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, Optional

import typer

from ....composition.cli import work_profile_commands
from ....kernel import UserMode
from ....network import NetworkPolicy
from ....projects import ProjectError
from ....translation import BookRefused, PreflightError
from .. import settings, translate_options
from ..options import NETWORK_POLICY_HELP, _invocation_max_cost, _selected_network_policy
from ..options import parse_max_cost, parse_style, parse_style_note
from ..render import _print_content_failure, _print_expected_error, console
from .translation_style import save_style, show_choice, style_context
from .translation_style import samples as show_samples
from ..work_profile_view import (
    GLOSSARY_ONLY, print_estimate, print_failure, print_generated, print_profiles, profile_consent,
)

ACTIONS_HELP = ("Escolha uma só ação: --generate, --edit, --approve, --clear, --samples, ou --style e "
                "--style-note.")


@dataclass(frozen=True, repr=False)
class ProfileContext:
    """The book, the folder its profiles live in, and the translator that would write or receive one."""

    mode: UserMode
    epub_path: Path
    commands: object
    key: object
    selected: object
    config: object

    def __repr__(self) -> str:
        return "ProfileContext()"


def _exit(summary: str, step: str, mode: UserMode, detail: str = "") -> NoReturn:
    _print_expected_error(summary, step, mode, detail=detail)
    raise typer.Exit(code=1)


def profile_context(mode, epub_path: Path, config, selected, target: str) -> ProfileContext:
    commands = work_profile_commands(settings._processing_dir(config))
    try:
        key = commands.key(epub_path, target)
    except BookRefused as refused:
        _print_content_failure(refused.code, mode, epub_path)
        raise typer.Exit(code=1) from None
    return ProfileContext(mode, epub_path, commands, key, selected, config)


def generate(context: ProfileContext, *, source: str | None, timeout: float, dry_run: bool,
             max_cost: int | None, network_policy) -> object | None:
    """Writes a draft, or estimates it. A refusal or a failed answer saves nothing and exits with code 1."""
    selected, config, mode = context.selected, context.config, context.mode
    resolved_source, _inferred = translate_options._resolve_source_language(source, context.epub_path, mode=mode)
    try:
        run = context.commands.generate(
            epub_path=context.epub_path, translator=selected.translator,
            model=selected.config.translator_models.get(selected.translator), source=resolved_source,
            target=context.key.target, url=selected.url, timeout=timeout,
            network_policy=_selected_network_policy(network_policy), remote_consent=profile_consent,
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
        return run
    if run.failure is not None:
        print_failure(run)
        raise typer.Exit(code=1)
    print_generated(run)
    return run


def edit(context: ProfileContext) -> None:
    """The draft, or else the approved profile, in $EDITOR. What comes back is the new draft once it is valid."""
    current = _profiles(context)
    base = current.draft or current.approved
    if base is None:
        _exit("Este livro não tem perfil para editar.", "Gere um rascunho com 'ayvu perfil <livro.epub> --generate'.",
              context.mode)
    text = context.commands.edit_text(base.profile.editable_json())
    if text is None:
        console.print("O perfil não mudou no editor. Nada foi salvo.")
        return
    try:
        updated = context.commands.save_edit(context.key, text)
    except ProjectError as error:
        field = getattr(error, "field", None)
        if field is None:
            _store_failure(error, context.mode)
        _exit(f"Perfil recusado: o campo '{field}' não segue o formato ({error.code}). O que estava salvo continua "
              "o mesmo.", "Edite de novo com --edit; 'dialogue_convention' aceita 'quotes' ou 'em_dash', e "
              "'decision' aceita 'keep' ou 'translate'.", context.mode, detail=str(error))
    print_profiles(updated, context.key.target)
    console.print("[green]Rascunho atualizado.[/green] Aprove com --approve para que as traduções o usem.")


def approve(context: ProfileContext) -> None:
    try:
        updated = context.commands.approve(context.key)
    except ProjectError as error:
        if str(error) == "no_draft":
            _exit("Não há rascunho para aprovar.", "Gere um com --generate ou edite o perfil com --edit.", context.mode)
        _store_failure(error, context.mode)
    print_profiles(updated, context.key.target)
    console.print("[green]Perfil aprovado.[/green] Toda tradução LLM deste livro para "
                  f"'{context.key.target}' passa a enviá-lo; mudar o perfil traduz de novo os trechos já em cache.")


def _profiles(context: ProfileContext):
    try:
        return context.commands.show(context.key)
    except ProjectError as error:
        _store_failure(error, context.mode)


def _store_failure(error: ProjectError, mode: UserMode) -> NoReturn:
    _exit("Não foi possível ler ou gravar o perfil da obra deste livro.",
          "Verifique as permissões da pasta de processamento, ou remova o perfil com --clear.", mode, detail=str(error))


def perfil(
    ctx: typer.Context,
    epub_path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True, help="O EPUB do livro."),
    generate_draft: bool = typer.Option(False, "--generate", help="Gera um rascunho com o modelo do tradutor."),
    edit_draft: bool = typer.Option(False, "--edit", help="Abre o rascunho no $EDITOR e o confere ao voltar."),
    approve_draft: bool = typer.Option(False, "--approve", help="Aprova o rascunho: as traduções passam a enviá-lo."),
    clear: bool = typer.Option(False, "--clear", help="Remove o perfil (rascunho e aprovado) deste livro."),
    samples: bool = typer.Option(False, "--samples", help="Mostra dois trechos do livro nos três estilos, conferidos."),
    style: Optional[str] = typer.Option(None, "--style", callback=parse_style,
                                        help="Salva o estilo de tradução do livro: fluente, equilibrado ou epoca."),
    style_note: Optional[str] = typer.Option(None, "--style-note", callback=parse_style_note,
                                             help="Salva a nota do leitor sobre a tradução do livro; \"\" a remove."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Com --generate ou --samples: estima; nada é enviado."),
    max_cost: Optional[str] = typer.Option(None, "--max-cost", metavar="USD", callback=parse_max_cost,
                                           help="Com --generate ou --samples: o custo máximo, em dólares."),
    target: Optional[str] = typer.Option(None, "--target", help="Idioma de destino do perfil."),
    source: Optional[str] = typer.Option(None, "--source", help="Idioma de origem; detectado do EPUB se omitido."),
    translator_name: Optional[str] = typer.Option(None, "--translator", help="ollama, anthropic ou openai."),
    model: Optional[str] = typer.Option(None, "--model", help="Modelo do tradutor."),
    url: Optional[str] = typer.Option(None, "--url", help="URL do tradutor; o padrão é a do provedor."),
    timeout: float = typer.Option(30.0, "--timeout", help="Tempo limite HTTP, em segundos."),
    network_policy: Optional[NetworkPolicy] = typer.Option(None, "--network-policy", help=NETWORK_POLICY_HELP),
) -> None:
    """Mostra, gera, edita, aprova ou remove o perfil da obra, e escolhe o estilo de tradução do livro."""
    mode = ctx.obj.get("mode", UserMode.DEVELOPER)
    choose = style is not None or style_note is not None
    if sum((generate_draft, edit_draft, approve_draft, clear, samples, choose)) > 1:
        _exit("Ações demais.", ACTIONS_HELP, mode)
    if (dry_run or max_cost is not None) and not (generate_draft or samples):
        _exit("--dry-run e --max-cost valem só com --generate ou --samples.", ACTIONS_HELP, mode)
    config = settings._load_existing_config_or_default()
    selected = settings._select_translator(config, mode, translator=translator_name, model=model, url=url)
    resolved_target = translate_options._resolve_target_language(target, None,
                                                                  default_target=config.default_target_language)
    context = profile_context(mode, epub_path, config, selected, resolved_target)
    glossary_only = context.commands.glossary_only(selected.translator)
    if glossary_only:
        console.print(f"[yellow]{GLOSSARY_ONLY}[/yellow]")
    if glossary_only and (generate_draft or samples or choose):
        raise typer.Exit(code=1)
    if samples or choose:
        styles = style_context(context)
        if choose:
            save_style(styles, style, style_note)
        else:
            show_samples(styles, source=source, timeout=timeout, dry_run=dry_run, max_cost=max_cost,
                         network_policy=network_policy)
    elif generate_draft:
        generate(context, source=source, timeout=timeout, dry_run=dry_run, max_cost=max_cost,
                 network_policy=network_policy)
    elif edit_draft:
        edit(context)
    elif approve_draft:
        approve(context)
    elif clear:
        try:
            removed = context.commands.clear(context.key)
        except ProjectError as error:
            _store_failure(error, mode)
        console.print("Perfil da obra removido." if removed else "Este livro não tinha perfil da obra. Nada mudou.")
    else:
        print_profiles(_profiles(context), resolved_target)
        if not glossary_only:
            show_choice(style_context(context))
