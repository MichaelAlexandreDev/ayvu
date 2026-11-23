"""The only harness module that reaches Ayvu's composition: the real providers and the dry run's estimator.

A real model is prepared exactly as ``ayvu translate`` prepares it, by the CLI root's
``run_translation_preflight``: LibreTranslate's preflight checks the server's languages under the network
policy; Ollama's finds the installed model and its digest; a remote provider's refuses a policy other
than ``remote``, reads its key from the provider's standard environment variable, asks the egress
consent gate and checks the model, in that order, before anything of the corpus is sent. The run's
meter (and its ``--max-cost``) rides on the binding, as composition puts it there for a translation.

A judge is prepared through the same preflight and becomes Ayvu's ``LlmReviewer`` over the binding's model, with
``LlmReviewSettings.from_translation`` and its own review meter, exactly as ``ayvu ai-review`` builds its
reviewer (``composition.builders.ai_review``); the judge's consent is the same ``--consent-remote`` flag.

There is no project here, so the consent gate is this invocation's: the answer is ``--consent-remote
PROVIDER``, the developer mode's explicit flag, and nothing is recorded. Builders are imported here and
nowhere else in the harness, so a change to them breaks one file, and its tests. ``llm_settings`` gives a dry
run the settings a model's run renders its requests with, as the CLI's own dry runs use it.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from ayvu.composition.builders.remote_consent import consent_scope
from ayvu.composition.builders.usage import DryRunEstimate, llm_settings, metered_binding
from ayvu.composition.cli import remote_egress_notice, run_translation_preflight
from ayvu.kernel import LanguagePair
from ayvu.provenance import ProvenanceValidationError, declared_model, valid_observed_model_name
from ayvu.providers import resolve_price
from ayvu.providers.llm import LlmReviewer, LlmReviewSettings, LlmSettings
from ayvu.translation import PreflightError

from .corpus import Corpus
from .sources import (
    LIBRETRANSLATE, LOCAL_PROVIDERS, OLLAMA, HarnessRefusal, ModelSpec, PreparedJudge, PreparedModel, cap_meter,
    judge_meter,
)

DEFAULT_LIBRETRANSLATE_URL = "http://localhost:5000"  # the CLI's --url default


def is_remote(provider: str) -> bool:
    return remote_egress_notice(provider) is not None


def known_provider(provider: str) -> bool:
    return provider in LOCAL_PROVIDERS or is_remote(provider)


def run_settings(spec: ModelSpec, translator_settings: dict | None) -> LlmSettings | None:
    """The settings a model translator's run renders its requests with; None for LibreTranslate. Nothing is sent."""
    return None if spec.provider == LIBRETRANSLATE else llm_settings(spec.provider, translator_settings)


def dry_run_estimate(spec: ModelSpec, corpus: Corpus, translator_settings: dict | None):
    """Ayvu's dry-run estimator (#380) over the requests the run would send; no counter, so nothing is sent."""
    estimate = DryRunEstimate(spec.provider, spec.model, resolve_price(spec.provider, spec.model), corpus.glossary,
                              corpus.source, corpus.target, None, translator_settings)
    for segment in corpus.segments:
        estimate.add(segment.request_text)
    return estimate.summary()


class InvocationConsent:
    """The consent gate of one harness invocation: a provider named in ``--consent-remote`` is agreed to."""

    def __init__(self, consented: frozenset[str]) -> None:
        self._consented = consented
        self.given: dict[str, dict] = {}

    def __repr__(self) -> str:
        return "InvocationConsent()"

    def require(self, notice) -> None:
        if notice.provider not in self._consented:
            raise PreflightError("Remote translation needs your consent. Nothing was sent.",
                                 f"Add --consent-remote {notice.provider} once you accept that the corpus goes to "
                                 f"{', '.join(notice.hosts)} ({notice.retention_claim}).",
                                 detail="remote_consent_refused")
        self.given[notice.provider] = {"provider": notice.provider, "hosts": list(notice.hosts),
                                       "retention_claim": notice.retention_claim, "text_version": notice.text_version,
                                       "given_at": datetime.now(UTC).isoformat(timespec="seconds")}


def write_corpus_book(corpus: Corpus, path: Path) -> Path:
    """The corpus as a one-chapter EPUB, for the preflight's book check; the harness never translates the file."""
    body = "".join(segment.html for segment in corpus.segments)
    chapter = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Corpus'
               f'</title></head><body>{body}</body></html>')
    opf = ('<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"'
           f' unique-identifier="b" version="3.0"><metadata><dc:identifier id="b">{corpus.corpus_id}</dc:identifier>'
           f'<dc:title>{corpus.corpus_id}</dc:title><dc:language>{corpus.source}</dc:language></metadata><manifest>'
           '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
           '<item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>'
           '<spine><itemref idref="c1"/></spine></package>')
    nav = ('<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" '
           'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Nav</title></head><body><nav epub:type="toc">'
           '<ol><li><a href="c1.xhtml">Corpus</a></li></ol></nav></body></html>')
    container = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                 '</rootfiles></container>')
    with ZipFile(path, "w") as archive:
        archive.writestr(ZipInfo("mimetype"), b"application/epub+zip", compress_type=ZIP_STORED)
        for name, content in (("META-INF/container.xml", container), ("OEBPS/content.opf", opf),
                              ("OEBPS/nav.xhtml", nav), ("OEBPS/c1.xhtml", chapter)):
            archive.writestr(name, content, compress_type=ZIP_DEFLATED)
    return path


def _check_model_name(spec: ModelSpec) -> None:
    """The identity rules of ``translator_models``, before any request: a declared label, or a model name."""
    try:
        if spec.provider == LIBRETRANSLATE:
            declared_model(spec.model)
        elif not valid_observed_model_name(spec.model):
            raise ProvenanceValidationError("invalid_model_name")
    except ProvenanceValidationError:
        raise HarnessRefusal(f"{spec.model!r} is not a valid model name for {spec.provider}. Nothing was sent.",
                             "A LibreTranslate label has 1 to 48 lowercase letters, digits, '.', '_' or '-'.",
                             "invalid_model_name") from None


def _check_spec(spec: ModelSpec) -> None:
    if not known_provider(spec.provider):
        raise HarnessRefusal(f"Unknown provider {spec.provider!r}. Nothing was sent.",
                             "Use libretranslate, ollama, or a remote provider Ayvu registers.", "unknown_provider")
    _check_model_name(spec)


class RealSource:
    """Ayvu's real adapters, built by composition. ``workdir`` holds the corpus book and nothing else."""

    mode = "real"

    def __init__(self, workdir: Path, corpus: Corpus, *, network_policy: str | None, consented: frozenset[str],
                 libretranslate_url: str = DEFAULT_LIBRETRANSLATE_URL, ollama_url: str | None = None,
                 timeout: float = 120.0, retries: int = 1, translator_settings: dict | None = None,
                 environ: dict | None = None) -> None:
        self._book = write_corpus_book(corpus, Path(workdir) / "corpus.epub")
        self._cache = Path(workdir) / "unused-cache.sqlite"  # the CLI root's cache check opens nothing
        self._network_policy = network_policy
        self._consent = InvocationConsent(consented)
        self._urls = {LIBRETRANSLATE: libretranslate_url, OLLAMA: ollama_url}
        self._timeout, self._retries = timeout, retries
        self._translator_settings = translator_settings or {}
        self._environ = environ

    def __repr__(self) -> str:
        return "RealSource()"

    def _configuration(self, spec: ModelSpec, corpus: Corpus) -> dict:
        configuration = {
            "translator_name": spec.provider, "epub_path": self._book, "cache_path": self._cache,
            "glossary_path": corpus.glossary_path, "url": self._urls.get(spec.provider), "timeout": self._timeout,
            "retries": self._retries, "language_pair": LanguagePair(corpus.source, corpus.target), "dry_run": False,
            "network_policy": self._network_policy,
        }
        if spec.provider != LIBRETRANSLATE:
            configuration.update(model=spec.model, workers=1)
        if is_remote(spec.provider):
            configuration["translator_settings"] = self._translator_settings
            if self._environ is not None:
                configuration["environ"] = self._environ
        return configuration

    def _preflight(self, spec: ModelSpec, corpus: Corpus):
        try:
            with consent_scope(self._consent):
                return run_translation_preflight(**self._configuration(spec, corpus))
        except PreflightError as error:
            raise HarnessRefusal(error.summary, error.next_step, error.detail) from None

    def prepare(self, spec: ModelSpec, corpus: Corpus, *, max_cost_micro_usd: int | None) -> PreparedModel:
        _check_spec(spec)
        price = resolve_price(spec.provider, spec.model)
        meter = cap_meter(spec, price, max_cost_micro_usd)
        prepared = self._preflight(spec, corpus)
        binding = metered_binding(getattr(prepared, "binding", None), spec.model, meter)
        provider = binding.provider(prepared.translator, binding.producer, prepared.glossary)
        return PreparedModel(spec, provider, binding.producer, getattr(binding, "settings", None), price, meter,
                             consent=self._consent.given.get(spec.provider),
                             network_policy=self._network_policy or "loopback")

    def prepare_judge(self, spec: ModelSpec, corpus: Corpus, *, max_cost_micro_usd: int | None) -> PreparedJudge:
        """``ai-review``'s reviewer: the model's preflight, then ``LlmReviewer`` with its own review meter."""
        if spec.provider == LIBRETRANSLATE:
            raise HarnessRefusal("LibreTranslate cannot judge a translation. Nothing was sent.",
                                 "Choose an LLM judge: ollama or a remote provider.", "reviewer_not_llm")
        _check_spec(spec)
        price = resolve_price(spec.provider, spec.model)
        meter = judge_meter(spec, price, max_cost_micro_usd)
        binding = self._preflight(spec, corpus).binding
        settings = LlmReviewSettings.from_translation(binding.settings)
        reviewer = LlmReviewer(binding.model(), binding.producer, settings=settings, meter=meter)
        return PreparedJudge(spec, reviewer, binding.producer, settings, price, meter,
                             consent=self._consent.given.get(spec.provider),
                             network_policy=self._network_policy or "loopback")
