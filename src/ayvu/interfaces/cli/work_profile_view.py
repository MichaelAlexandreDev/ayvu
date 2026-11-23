"""How a book's work profile (#418) reads in the terminal, how it is edited, and the consent its generation asks.

The profile is the reader's to check, so it is shown here in full; it never goes to a report, a log or an
error message, where only its digest may appear. Its text came from a model, so it is printed without markup.
"""
from __future__ import annotations

import typer
from rich.markup import escape
from rich.table import Table

from .options import _invocation_remote_consent
from .render import console
from .usage_report import budget_line, estimate_rows, usage_rows

GLOSSARY_ONLY = ("LibreTranslate segue apenas o glossário: ele não recebe o perfil da obra nem o estilo de tradução. "
                 "O perfil e o estilo valem para tradutores LLM (ollama, anthropic ou openai).")
DIALOGUE = {"quotes": "aspas", "em_dash": "travessão"}
DECISIONS = {"keep": "manter", "translate": "traduzir"}
LABELS = (("genre", "Gênero"), ("period_and_setting", "Época e ambientação"), ("narrator", "Narrador"),
          ("register", "Registro"), ("forms_of_address", "Formas de tratamento"))
FAILURES = {
    "provider_refusal": "O modelo recusou escrever o perfil.",
    "provider_output_truncated": "A resposta do modelo foi cortada pelo limite de tamanho.",
    "provider_output_invalid": "A resposta do modelo não seguiu o formato do perfil.",
    "cost_budget_reached": "O pedido do perfil não cabe no limite de custo (--max-cost). Nada foi enviado.",
}


def _names(profile) -> str:
    if not profile.recurring_names:
        return "-"
    return "; ".join(f"{item.name} ({DECISIONS[item.decision]}{': ' + item.note if item.note else ''})"
                     for item in profile.recurring_names)


def print_profile(title: str, stored) -> None:
    profile = stored.profile
    table = Table(title=title, show_header=False)
    table.add_column("Campo", style="bold")
    table.add_column("Valor")
    for field, label in LABELS:
        table.add_row(label, escape(getattr(profile, field)))
    table.add_row("Diálogo", f"{DIALOGUE[profile.dialogue_convention]} ({profile.dialogue_convention})")
    table.add_row("Nomes recorrentes", escape(_names(profile)))
    table.add_row("Notas", escape(profile.notes) or "-")
    table.add_row("Origem", escape(f"{stored.generated_by}, {stored.saved_at}"))
    table.add_row("Identificador", profile.digest[:19])
    console.print(table)


def print_profiles(profiles, target: str) -> None:
    """Both states, the approved one first: it is the one a translation sends."""
    if profiles.approved is None and profiles.draft is None:
        console.print(f"Este livro não tem perfil da obra para '{target}'.")
        return
    if profiles.approved is not None:
        print_profile(f"Perfil da obra aprovado ({target}): enviado em toda tradução LLM deste livro",
                      profiles.approved)
    if profiles.draft is not None:
        print_profile(f"Rascunho do perfil da obra ({target}): não é enviado antes de --approve", profiles.draft)


def _table(title: str, rows: list[tuple[str, str]]) -> None:
    table = Table(title=title)
    table.add_column("Métrica")
    table.add_column("Valor")
    for name, value in rows:
        table.add_row(name, value)
    console.print(table)


def print_estimate(run) -> None:
    _table("Estimativa do perfil da obra", [("Tradutor", f"{run.provider}:{run.model}"),
                                             *estimate_rows(run.estimate), ("Requests sent", "0")])
    console.print("Nada foi enviado e nenhum rascunho foi salvo.")


def print_failure(run) -> None:
    """A typed failure, without the answer or the sample."""
    console.print(f"[red]{FAILURES.get(run.failure, f'O perfil não pôde ser gerado ({run.failure}).')}[/red]")
    console.print("Nenhum rascunho foi salvo; o perfil aprovado, se houver, continua o mesmo.")
    if run.failure == "cost_budget_reached" and run.usage is not None:
        console.print(budget_line(run.usage))
    elif run.usage is not None:
        _table("Uso do perfil da obra", usage_rows(run.usage))


def print_generated(run) -> None:
    print_profile(f"Rascunho do perfil da obra ({run.key.target})", run.profiles.draft)
    if run.usage is not None:
        _table("Uso do perfil da obra", usage_rows(run.usage))
    console.print("[green]Rascunho salvo.[/green] Ele não é enviado até ser aprovado: confira, corrija com --edit "
                  "e aprove com --approve.")


def profile_consent(notice) -> bool:
    """The project's remote consent (#379), in plain words: a profile sends a sample of the book."""
    selected = _invocation_remote_consent.get()
    if selected is not None:
        return selected
    hosts = ", ".join(host.rsplit(":", 1)[0] for host in notice.hosts)
    console.print(f"[bold]Perfil da obra com {notice.provider}[/bold]")
    console.print("Uma amostra do texto visível do livro (cerca de 6.000 tokens), seu título e seus autores sairão "
                  f"deste computador, por HTTPS, para {hosts}.")
    console.print("Nomes de arquivo, pastas e configurações não são enviados. A chave de API é lida do ambiente e "
                  "nunca é salva.")
    console.print(f"Política de retenção declarada pelo provedor: {notice.retention_claim}")
    console.print("É o mesmo consentimento que uma tradução com este provedor pede; 'ayvu consent revoke "
                  "<livro.epub>' o remove.")
    return typer.confirm(f"Enviar o texto deste livro para {notice.provider}?", default=False)
