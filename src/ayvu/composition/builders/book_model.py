"""A book-level call to the configured translator model, outside a translation job (#418).

What such a call shares with a translation by that model: the preflight that prepares its binding (the network
policy, the credential, the model check and, for a remote provider, the project's remote consent, asked once) and
its own meter and ``--max-cost`` cap, refused before anything is sent when no price is known. The request is any
object with the book's ``epub_path``, ``processing_dir``, languages, ``url``, ``timeout``, ``network_policy``,
``remote_consent``, ``max_cost``, ``prices`` and ``translator_settings``.
"""
from __future__ import annotations

from ...kernel import LanguagePair
from ...translation import PreflightError, RunMeter
from .ollama import OLLAMA, ollama_preflight
from .project_resolution import resolve_translation_project
from .remote import is_remote, remote_preflight
from .remote_consent import ConsentGate, consent_scope
from .usage import run_price

# The project a remote call's consent is recorded in: the one a default translation of the book with this
# translator and language uses, so that translation does not ask again.
DEFAULT_CHUNK_LIMIT = 3000


def operation_meter(name: str, model: str, request, operation: str) -> RunMeter:
    price = run_price(name, model, request.prices)
    if request.max_cost is not None and price is None:
        raise PreflightError(f"No price is known for {name} model {model}, so --max-cost cannot be enforced. "
                             "Nothing was sent.",
                             f"Add prices.{name}.<model> to config.json (US dollars per million tokens), "
                             "or run without --max-cost.", detail="price_unknown")
    return RunMeter(name, model, price, max_cost_micro_usd=request.max_cost, operation=operation)


def consent_project(request, name: str) -> str:
    return resolve_translation_project(
        request.processing_dir, request.epub_path, source=request.source, target=request.target, glossary_path=None,
        profile_name=None, translator=name, url=request.url, chunk_limit=DEFAULT_CHUNK_LIMIT, translate_metadata=False,
        translate_alt_text=False, chapters=None, translation_memory=None).project.project_id


def _book_checks(**_checked) -> None:
    """The book part of a translation's preflight, for a book-level call: its book was already read for the
    call's sample, and such a call uses no glossary (so none is returned) and no cache."""
    return None


def model_binding(name: str, model: str, request):
    """The model's binding, through the preflight a translation with it runs. No glossary is used."""
    common = dict(book_checks=_book_checks, epub_path=request.epub_path, cache_path=None,
                  glossary_path=None, url=request.url, timeout=request.timeout, retries=0,
                  language_pair=LanguagePair(request.source, request.target), network_policy=request.network_policy,
                  cache_check=lambda _path: None, model=model, workers=1)
    if name == OLLAMA:
        return ollama_preflight(**common).binding
    if not is_remote(name):
        raise PreflightError("Tradutor desconhecido.", "Use ollama, anthropic ou openai.", detail="unknown_translator")
    try:
        project_id = consent_project(request, name)
    except ValueError as error:
        raise PreflightError("Não foi possível abrir o projeto local deste livro. Nada foi enviado.",
                             "Verifique as permissões da pasta de processamento e tente novamente.",
                             detail=str(error)) from None
    with consent_scope(ConsentGate(request.processing_dir, project_id, request.remote_consent)):
        return remote_preflight(translator_name=name, translator_settings=request.translator_settings,
                                **common).binding
