"""Guided review (#385): review with the LLM, decide on the suggestions one by one or in bulk, publish the EPUB."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import typer
from rich.table import Table

from ....composition.cli import open_review_progress
from ....kernel import UserMode
from ....preferences import AyvuConfig
from ....review import ReviewExchangeError
from .. import settings
from ..commands import ai_review as ai_review_command, review as apply_command
from ..options import DEFAULT_CACHE_PATH
from ..render import console
from .preferences import _update_guided_settings

REVIEWERS = ("ollama", "anthropic", "openai")
REVIEW_WITH_AI, REVIEW_SUGGESTIONS, REVIEW_PUBLISH, REVIEW_BACK = "1", "2", "3", "0"
ACCEPT, EDIT, KEEP, SKIP, QUIT = "a", "e", "r", "p", "s"
_FINDINGS = "mistranslation, omission, addition, terminology, fluency, style"
_EDIT_ERRORS = {
    "empty_review_text": "O texto não pode ficar vazio.",
    "cell_too_large": "O texto é grande demais.",
    "invalid_text": "O texto tem caracteres que o EPUB não aceita.",
    "protected_content_changed": "O texto mudou uma parte protegida (marca, link ou código) do original.",
    "duplicate_placeholder": "Uma marca __AYVU_TAG_n__ aparece mais de uma vez.",
    "unknown_placeholder": "Há uma marca __AYVU_TAG_n__ que o original não tem.",
    "missing_placeholder": "Falta uma marca __AYVU_TAG_n__ do original.",
    "invalid_placeholder_order": "As marcas __AYVU_TAG_n__ precisam ficar na mesma ordem do original.",
    "malformed_placeholder": "Há uma marca interna danificada.",
    "foreign_placeholder": "Há uma marca que não é deste trecho.",
}


def _run_guided_review(config: AyvuConfig, ctx: typer.Context | None = None) -> None:
    while True:
        table = Table(title="Revisão")
        table.add_column("Opção")
        table.add_column("Ação")
        for key, label in ((REVIEW_WITH_AI, "Revisar com IA"), (REVIEW_SUGGESTIONS, "Revisar as sugestões"),
                           (REVIEW_PUBLISH, "Gerar o EPUB revisado"), (REVIEW_BACK, "Voltar")):
            table.add_row(key, label)
        console.print(table)
        choice = typer.prompt("Escolha uma opção", default=REVIEW_BACK).strip()
        try:
            if choice == REVIEW_WITH_AI:
                config = _review_with_ai(config)
            elif choice == REVIEW_SUGGESTIONS:
                _review_suggestions()
            elif choice == REVIEW_PUBLISH:
                _publish(ctx)
            elif choice == REVIEW_BACK:
                return
            else:
                console.print("[red]Opção desconhecida.[/red]")
        except typer.Exit:
            continue  # the command already said why; the menu stays open


def _paths(second: str) -> tuple[Path, Path]:
    epub = Path(typer.prompt("Caminho do EPUB original")).expanduser()
    package = Path(typer.prompt(second)).expanduser()
    return epub, package


def _review_with_ai(config: AyvuConfig) -> AyvuConfig:
    """Choose the reviewer (saved like the translator's model, in translator_models) and run ai-review."""
    provider = typer.prompt("Revisor (ollama, anthropic ou openai)", default=_saved_reviewer(config)).strip().lower()
    if provider not in REVIEWERS:
        console.print("[red]Revisor desconhecido.[/red] O LibreTranslate traduz, mas não revisa.")
        return config
    model = typer.prompt(f"Modelo de {provider}", default=config.translator_models.get(provider, "")).strip()
    if not model:
        console.print("Cancelado: informe o modelo do revisor.")
        return config
    if config.translator_models.get(provider) != model:
        config = _update_guided_settings(settings.configuration_store(), config,
                                         replace(config, translator_models={**config.translator_models,
                                                                            provider: model}))
    epub, package = _paths("Caminho do pacote de revisão (CSV)")
    console.print("A revisão não aplica nada: as sugestões vão para um pacote novo.")
    ai_review_command.review_with_ai(UserMode.COMMON, epub, package, f"{provider}:{model}", None, False, False,
                                     None, DEFAULT_CACHE_PATH, None, 30.0, None, None)
    return config


def _saved_reviewer(config: AyvuConfig) -> str:
    return next((name for name in REVIEWERS if name in config.translator_models), "ollama")


def _publish(ctx: typer.Context | None) -> None:
    epub, package = _paths("Caminho do pacote revisado (CSV)")
    apply_command.apply_review(ctx, epub, package, None, False, False)


def _open(package: Path):
    try:
        return open_review_progress(package)
    except ReviewExchangeError as error:
        console.print("[red]Este arquivo não é um pacote de revisão com IA (versão 3) válido.[/red]"
                      f" Rode a revisão com IA primeiro. ({error.code})")
        return None


def _review_suggestions() -> None:
    package = Path(typer.prompt("Caminho do pacote de revisão com sugestões (CSV)")).expanduser()
    progress = _open(package)
    if progress is None:
        return
    counts = progress.counts()
    console.print(f"{counts.suggestions_pending} sugestão(ões) esperando decisão; {counts.reviewed} linha(s) já decidida(s).")
    if not counts.suggestions_pending:
        return
    mode = typer.prompt("Decidir uma a uma (1) ou em lote (2)", default="1").strip()
    try:
        if mode == "2":
            _bulk(progress)
        else:
            _one_by_one(progress)
    except ReviewExchangeError as error:
        console.print(f"[red]Não foi possível salvar a decisão no pacote.[/red] Nada mais foi alterado. ({error.code})")


def _bulk(progress) -> None:
    findings = _split(typer.prompt(f"Achados ({_FINDINGS}; vazio = todos)", default=""))
    severities = _split(typer.prompt("Gravidades (minor, major, critical; vazio = todas)", default=""))
    try:
        unit_ids = progress.matching(findings, severities)
    except ReviewExchangeError:
        console.print("[red]Achado ou gravidade desconhecido.[/red]")
        return
    if not unit_ids:
        console.print("Nenhuma sugestão pendente corresponde. Nada foi alterado.")
        return
    if typer.confirm(f"Aceitar {len(unit_ids)} sugestão(ões)? Cada linha vira revisada com o texto sugerido.",
                     default=False):
        console.print(f"[green]{progress.accept(unit_ids)} sugestão(ões) aceita(s) e salvas no pacote.[/green]")
    else:
        console.print("Nada foi alterado.")


def _split(text: str) -> tuple[str, ...]:
    return tuple(item.strip().lower() for item in text.replace(",", " ").split() if item.strip())


def _show(card, position: int, total: int) -> None:
    console.print(f"\n[bold]Sugestão {position} de {total}[/bold]  achado: {card.finding}  gravidade: {card.severity}")
    console.print(f"Original:  {card.source}")
    console.print(f"Máquina:   {card.machine}")
    console.print(f"Motivo:    {card.reason or '-'}")
    console.print(f"Sugestão:  {card.suggestion}")


def _one_by_one(progress) -> None:
    cards = progress.cards()
    for position, card in enumerate(cards, start=1):
        _show(card, position, len(cards))
        while True:
            action = typer.prompt("[a] aceitar  [e] editar  [r] rejeitar (manter a tradução de máquina)  "
                                  "[p] pular  [s] sair", default=SKIP).strip().lower()
            if action == ACCEPT:
                progress.accept((card.unit_id,))
            elif action == KEEP:
                progress.keep(card.unit_id)
            elif action == EDIT:
                if not _edit(progress, card):
                    continue
            elif action == SKIP:
                break
            elif action == QUIT:
                console.print("O progresso está salvo no pacote; abra o mesmo arquivo para continuar.")
                return
            else:
                console.print("[red]Opção desconhecida.[/red]")
                continue
            break
    console.print("Fim das sugestões. Use 'Gerar o EPUB revisado' para publicar.")


def _edit(progress, card) -> bool:
    text = typer.prompt("Sua tradução (mantenha as marcas __AYVU_TAG_n__ como estão)")
    try:
        progress.edit(card.unit_id, text)
    except ReviewExchangeError as error:
        console.print(f"[red]{_EDIT_ERRORS.get(error.code, 'O texto não passou na checagem.')}[/red] Nada foi salvo.")
        return False
    return True
