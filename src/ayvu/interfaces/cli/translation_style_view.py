"""How a book's translation style (#419) reads in the terminal: the choice, the samples screen and its consent.

The passages and their versions are the reader's to compare, so they are shown here in full; they never go to a
report, a log or an error message. A version's text came from a model, so it is printed without markup.
"""
from __future__ import annotations

import typer
from rich.markup import escape
from rich.table import Table

from .options import _invocation_remote_consent
from .render import console
from .usage_report import budget_line, estimate_rows, format_usd, usage_rows

QUESTION = "Como você quer que este livro seja traduzido?"
LABELS = {"fluente": "Fluente e atual", "equilibrado": "Equilibrado", "epoca": "Fiel à época"}
KEYS = {"1": "fluente", "2": "equilibrado", "3": "epoca"}
NUMBERS = {style: number for number, style in KEYS.items()}
KINDS = {"narrative": "narrativo", "dialogue": "com diálogo", "longest": "o mais longo do livro"}
HIDDEN_REASONS = {
    "provider_refusal": "o modelo recusou traduzir",
    "provider_output_truncated": "a resposta foi cortada pelo limite de tamanho",
    "provider_output_invalid": "a resposta não seguiu o formato",
    "provider_empty_result": "a resposta veio vazia",
    "cost_budget_reached": "não coube no limite de custo (--max-cost)",
    "cancelled_before_request": "cancelada",
}


def describe(choice) -> str:
    note = "" if choice.note is None else f"; nota: {escape(choice.note)}"
    return f"{LABELS[choice.style]} ({choice.style}){note}"


def print_choice(stored, target: str) -> None:
    if stored is None:
        console.print(f"Estilo de tradução ({target}): Equilibrado (equilibrado), o padrão; nenhum foi escolhido.")
        return
    console.print(f"Estilo de tradução ({target}): {describe(stored.choice)}. Escolhido em {stored.saved_at}.")


def print_saved(stored, target: str) -> None:
    print_choice(stored, target)
    console.print("[green]Estilo salvo.[/green] Toda tradução LLM deste livro para "
                  f"'{target}' passa a usá-lo; mudar o estilo ou a nota traduz de novo os trechos já em cache.")


def _hidden(version) -> str:
    code = version.failure or ""
    if version.status == "hidden" and code in HIDDEN_REASONS:
        return f"não mostrada: ao refazer, {HIDDEN_REASONS[code]}"
    if version.status == "hidden":
        return f"não mostrada: a revisão achou um erro de sentido ({code}) mesmo depois de refazer"
    return f"não mostrada: {HIDDEN_REASONS.get(code, f'a tradução falhou ({code})')}"


def offered_styles(run) -> tuple[str, ...]:
    """The styles with at least one version shown, in order."""
    return tuple(style for style in LABELS if any(version.style == style and version.shown for version in run.versions))


def print_samples(run) -> None:
    if run.passages.short:
        console.print("[yellow]Este livro não tem um trecho narrativo e um com diálogo de 100 palavras ou mais: "
                      "as amostras usam os trechos mais longos que ele tem.[/yellow]")
    if run.with_profile:
        console.print("As amostras usam o perfil da obra aprovado deste livro.")
    for index, passage in enumerate(run.passages.passages):
        console.rule(f"Trecho {index + 1} ({KINDS[passage.kind]}, {passage.words} palavras)")
        console.print(escape(passage.text))
        for version in (item for item in run.versions if item.passage == index):
            label = f"[bold][{NUMBERS[version.style]}] {LABELS[version.style]}[/bold]"
            if not version.shown:
                console.print(f"{label}: {_hidden(version)}.")
                continue
            mark = (f" [yellow](não conferida: a revisão falhou, {version.failure})[/yellow]"
                    if version.status == "unchecked" else " (refeita após a revisão)" if version.status == "redone"
                    else "")
            console.print(f"{label}{mark}")
            console.print(escape(version.text))
    for style in LABELS:
        if style not in offered_styles(run):
            console.print(f"[yellow]{LABELS[style]} não é oferecido: nenhuma das suas versões pôde ser mostrada.[/yellow]")
    if run.usage is not None:
        _table("Uso das amostras de estilo", usage_rows(run.usage))
    console.print("As amostras não foram salvas nem guardadas em cache.")


def print_interrupted(run) -> None:
    console.print("[yellow]Amostras canceladas: nenhum pedido a mais foi enviado e nada foi salvo.[/yellow]")
    if run.usage is not None and run.usage.max_cost_micro_usd is not None:
        console.print(budget_line(run.usage))


def _table(title: str, rows: list[tuple[str, str]]) -> None:
    table = Table(title=title)
    table.add_column("Métrica")
    table.add_column("Valor")
    for name, value in rows:
        table.add_row(name, value)
    console.print(table)


def print_estimate(run) -> None:
    _table("Estimativa das amostras de estilo", [("Tradutor", f"{run.provider}:{run.model}"),
                                                 *estimate_rows(run.estimate), ("Requests sent", "0")])
    console.print(f"Se toda versão precisar ser refeita: até {run.worst.calls} pedidos e "
                  f"{format_usd(run.worst.worst_cost_micro_usd)} no pior caso.")
    console.print("Nada foi enviado.")


def samples_consent(notice) -> bool:
    """The project's remote consent (#379), in plain words: the samples send two passages of the book."""
    selected = _invocation_remote_consent.get()
    if selected is not None:
        return selected
    hosts = ", ".join(host.rsplit(":", 1)[0] for host in notice.hosts)
    console.print(f"[bold]Amostras de estilo com {notice.provider}[/bold]")
    console.print("Dois trechos do texto visível do livro (cerca de 100 a 250 palavras cada) e as suas traduções "
                  f"sairão deste computador, por HTTPS, para {hosts}: seis traduções, as suas revisões e, se preciso, "
                  "uma nova tradução de cada versão com erro.")
    console.print("Nomes de arquivo, pastas e configurações não são enviados. A chave de API é lida do ambiente e "
                  "nunca é salva.")
    console.print(f"Política de retenção declarada pelo provedor: {notice.retention_claim}")
    console.print("É o mesmo consentimento que uma tradução com este provedor pede; 'ayvu consent revoke "
                  "<livro.epub>' o remove.")
    return typer.confirm(f"Enviar estes trechos do livro para {notice.provider}?", default=False)
