"""CLI defaults and option help shared by the commands, and the network policy chosen for this invocation."""
from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path
import typer
from ...network import NetworkPolicy
from ...preferences import MODEL_TRANSLATORS
from ...providers import ProviderSetupError, micro_usd
from ...providers.llm import STYLES, LlmCoreError, check_note


DEFAULT_SOURCE_LANGUAGE = "en"
DEFAULT_TARGET_LANGUAGE = "pt"
DEFAULT_TRANSLATOR_URL = "http://localhost:5000"
NETWORK_POLICY_HELP = ("Política HTTP desta execução: none bloqueia DNS/sockets; loopback (padrão) permite somente HTTP local; "
                       "remote permite também HTTPS aos hosts que um provedor remoto declara. "
                       "Não é salva. Leitores externos ficam fora da garantia offline.")
MAX_COST_HELP = ("Stop this translate, resume or LLM review before a request would take its cost past this amount, in US "
                 "dollars. A translation then ends FAILED, publishes no EPUB and can be resumed; an LLM review writes "
                 "nothing. A model with no known price is refused.")
NO_BATCH_HELP = ("Send one text per request to an LLM translator in this translate or resume, instead of a chapter's "
                 "texts in batches. Batched and single translations are stored apart. Not saved; "
                 "translator_settings.<translator>.batch \"off\" in config.json sets it for good.")
STYLE_HELP = ("Translation style of an LLM translator for this translate or resume: fluente, equilibrado or epoca. "
              "It overrides the book's choice ('ayvu perfil <book> --style') for this run only and is not saved.")
STYLE_NOTE_HELP = ("The reader's note sent to an LLM translator in this translate or resume, over the book's note; "
                   "\"\" sends none. Not saved.")
CONSENT_REMOTE_HELP = ("Developer mode: record this project's consent to send the book's visible text and glossary terms "
                       "(and, for an LLM review, the machine translation) to the selected remote provider. Without it, "
                       "a remote translation or review is refused.")


_invocation_network_policy: ContextVar[NetworkPolicy | None] = ContextVar("network_policy", default=None)
# The invocation's answer to a remote egress notice: True (the flag), False (developer mode without it),
# or None, which means the guided and common modes ask. Never saved.
_invocation_remote_consent: ContextVar[bool | None] = ContextVar("remote_consent", default=None)
# This invocation's --max-cost, in micro-dollars, or None for no cap. Never saved (#380).
_invocation_max_cost: ContextVar[int | None] = ContextVar("max_cost", default=None)
# This invocation's --no-batch: one unit per request to an LLM translator (#410). Never saved.
_invocation_no_batch: ContextVar[bool] = ContextVar("no_batch", default=False)
# This invocation's --style and --style-note (#419), or None when not given. Never saved.
_invocation_style: ContextVar[tuple[str | None, str | None]] = ContextVar("style", default=(None, None))
DEFAULT_CACHE_PATH = Path(".cache/traducoes.sqlite")
DEFAULT_PREVIEW_DOCUMENT_LIMIT = 12
DEFAULT_RETRY_BACKOFF = 0.5
DEFAULT_RETRY_BACKOFF_MAX = 8.0


def _selected_network_policy(value: NetworkPolicy | None = None) -> NetworkPolicy | None:
    """Read CLI request input only; composition resolves the compatibility default.

    Guided menus, settings and recovery keep the invocation's selection without
    persisting it in preferences, projects or checkpoints.
    """
    if value is not None:
        return value
    return _invocation_network_policy.get()


def parse_style(value: str | None) -> str | None:
    if value is None:
        return None
    style = value.strip().lower()
    if style not in STYLES:
        raise typer.BadParameter("use fluente, equilibrado ou epoca")
    return style


def parse_style_note(value: str | None) -> str | None:
    """The note as typed; "" means no note. A note too long or with control characters is refused."""
    if value is None:
        return None
    try:
        check_note(value)
    except LlmCoreError:
        raise typer.BadParameter("use uma nota de até 500 caracteres, sem caracteres de controle") from None
    return value


def parse_max_cost(value: str | None) -> int | None:
    """``--max-cost`` in micro-dollars, rounded down so the cap is never raised."""
    if value is None:
        return None
    try:
        return micro_usd(value.strip())
    except ProviderSetupError:
        raise typer.BadParameter("use an amount in US dollars, such as 2.50") from None


# Options whose effects are restricted to particular command paths.
_ROOT_USES = {
    "--max-cost": {"translate", "resume", "ai-review", "perfil"},
    "--no-batch": {"translate", "resume"},
    "--style": {"translate", "resume"},
    "--style-note": {"translate", "resume"},
    "--consent-remote": {"translate", "resume", "ai-review", "perfil"},
}


class PlacementCommand(typer.core.TyperCommand):
    """Keep Click's error and suggestions while adding root placement guidance."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except typer.TyperException as error:
            option = getattr(error, "option_name", None)  # only the "No such option" error has one
            if option == "--mode" or ctx.info_name in _ROOT_USES.get(option, set()):
                value = "" if option in {"--no-batch", "--consent-remote"} else " 1" if option == "--max-cost" else " VALOR"
                error.message += f". Use antes do comando: ayvu {option}{value} {ctx.info_name} ..."
            raise


def check_root_placement(ctx):
    """Refuse ignored preview settings and warn about unused translation controls."""
    command = ctx.invoked_subcommand
    if command is None:
        return
    target = ctx.command.get_command(ctx, command)
    available = {opt for param in target.params for opt in getattr(param, "opts", ())}
    for name, option in (("translator_name", "--translator"), ("model", "--model"),
                         ("url", "--url"), ("preview", "--preview")):
        if ctx.get_parameter_source(name).name == "COMMANDLINE":
            detail = f"use {option} depois de {command}" if option in available else f"{command} não aceita {option}"
            raise typer.BadParameter(f"{option} na raiz é só para preview; {detail}.")
    unused = [option for option, commands in _ROOT_USES.items()
              if command not in commands and ctx.get_parameter_source(option[2:].replace("-", "_")).name == "COMMANDLINE"]
    if unused:
        typer.echo(f"Aviso: {', '.join(unused)} sem efeito em {command}.", err=True)


# The preferences registry is the source of names accepted by translator selection.
TRANSLATOR_NAMES = ", ".join(MODEL_TRANSLATORS)
